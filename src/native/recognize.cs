using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Diagnostics;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using Windows.Media.Ocr;
using Windows.Graphics.Imaging;
using Windows.Globalization;
using Windows.Storage.Streams; using System.Threading;
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
public static class Strip {
 public static int[] Start=new int[4];
 public static byte[] Read(string path,int delta){
  using(var b=new Bitmap(path)){
   if(b.Width!=2560 || b.Height!=64) throw new ArgumentException("Expected 2560x64");
   var data=b.LockBits(new Rectangle(0,0,2560,64),ImageLockMode.ReadOnly,PixelFormat.Format32bppArgb);
   var pixels=new byte[64*data.Stride];
   Marshal.Copy(data.Scan0,pixels,0,pixels.Length);
   b.UnlockBits(data);
   // Stack cards with whitespace so the line detector cannot merge neighbours.
   var output=new byte[680*320*4];
   for(int i=0;i<output.Length;i++) output[i]=255;
   for(int s=0;s<4;s++){
    int right=-1,left=312,count=0;
    var ink=new bool[64,312];
    for(int y=0;y<64;y++)
     for(int x=0;x<312;x++){
      int k=y*data.Stride+4*(639+323*s+x);
      int r=pixels[k+2],g=pixels[k+1],blue=pixels[k];
      if(Math.Abs(r-194)>29+delta || Math.Abs(g-169)>27+delta || Math.Abs(blue-92)>28+delta || g-blue<48-delta/3 || r-g<9) continue;
      ink[y,x]=true;
      if(y<34) { right=Math.Max(right,x); count++; }
      else left=Math.Min(left,x);
     }
    Start[s]=left;
    bool wrapped=count>100;
    int shift=wrapped?right+10-left:0;
    for(int y=0;y<64;y++)
     for(int x=0;x<312;x++)
      if(ink[y,x] && (wrapped || y>=34)){
       int j=4*((80*s+20+(y>=34?y-29:y))*680+12+x+(y>=34?shift:0));
       output[j]=output[j+1]=output[j+2]=0;
      }
   }
   return output;
  }
 }
}
public class Advisor {
 static string Key(string s){return Regex.Replace(s??"", @"\s+","");}
 public static int Main(string[] args){
  try{
   if(args.Length<2)throw new ArgumentException("Usage: recognize.exe catalog.txt image.png [image.png...]");
   var cat=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
   foreach(var line in File.ReadAllLines(args[0])){var name=line.Trim();if(name.Length==0)continue;string k=Key(name);if(cat.ContainsKey(k))cat[k]=null;else cat.Add(k,name);}
   var engine=OcrEngine.TryCreateFromLanguage(new Language("en-US"));
   if(engine==null)throw new Exception("English OCR unavailable");
   var json=new JavaScriptSerializer();
   foreach(var path in args.Skip(1)){
    var sw=Stopwatch.StartNew();
    var best=new string[4];
    var names=new HashSet<string>[4];
    for(int i=0;i<4;i++)names[i]=new HashSet<string>();
    foreach(int delta in new int[]{0,3,5,7,10,13,18,24,30}){
    var bytes=Strip.Read(path,delta);
    var raw=new string[]{"","","",""};
    using(var writer=new DataWriter()){ writer.WriteBytes(bytes); using(var bitmap=SoftwareBitmap.CreateCopyFromBuffer(writer.DetachBuffer(),BitmapPixelFormat.Bgra8,680,320)){
     var op=engine.RecognizeAsync(bitmap); using(var done=new ManualResetEvent(false)){ op.Completed=(o,status)=>done.Set(); if(!done.WaitOne(10000))throw new TimeoutException("OCR timeout"); } var result=op.GetResults();
     foreach(var line in result.Lines.OrderBy(l=>l.Words[0].BoundingRect.Y)){
      int slot=(int)Math.Floor(line.Words[0].BoundingRect.Y/80);
      if(slot<0||slot>=4)throw new Exception("OCR line out of bounds");
      raw[slot]=(raw[slot]+" "+line.Text).Trim();
     }
    }
    } 
    for(int i=0;i<4;i++){
      string candidate;
      if(best[i]==null) best[i]=raw[i];
      if(!cat.TryGetValue(Key(raw[i]),out candidate)||candidate==null) continue;
      if(candidate.EndsWith("Forma Blueprint") && Math.Abs(Strip.Start[i]-(candidate.StartsWith("2 X ")?40:63))>10) continue;
      names[i].Add(candidate); best[i]=raw[i];
    }
    if(names.All(n=>n.Count==1)&&delta==0) break;
    }
    var cards=new List<object>();
    for(int i=0;i<4;i++){string label=names[i].Count==1?names[i].First():null;string item=label;int? qty=label==null?(int?)null:1;
     if(label=="2 X Forma Blueprint"){item="Forma Blueprint";qty=2;}
     cards.Add(new {slot=i+1,raw=best[i],label=label,item=item,quantity=qty});
    }
    Console.WriteLine(json.Serialize(new {file=Path.GetFileName(path),ms=sw.Elapsed.TotalMilliseconds,cards=cards}));
   }
   return 0;
  }catch(Exception e){Console.Error.WriteLine(e.ToString());return 1;}
 }
}
