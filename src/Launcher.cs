using System;
using System.IO;
using System.Diagnostics;
using System.Threading;
using System.Windows.Forms;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text;
class Tray : ApplicationContext {
    readonly NotifyIcon icon = new NotifyIcon();
    readonly Process worker = new Process();
    readonly Control dispatcher = new Control();
    readonly ToolStripMenuItem pause;
    bool stopping;
    [DllImport("user32.dll")] static extern bool DestroyIcon(IntPtr h);
    static Icon Diamond() {
        using(var b=new Bitmap(32,32)) using(var g=Graphics.FromImage(b)) {
            g.SmoothingMode=System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            var pts=new Point[]{new Point(16,1),new Point(30,16),new Point(16,31),new Point(2,16)};
            g.FillPolygon(Brushes.MidnightBlue,pts);
            using(var pen=new Pen(Color.FromArgb(255,207,119),3))g.DrawPolygon(pen,pts);
            g.FillEllipse(Brushes.Gold,12,12,8,8);
            var h=b.GetHicon();
            try{return (Icon)Icon.FromHandle(h).Clone();}finally{DestroyIcon(h);}
        }
    }
    public Tray(string dir) {
        string runtime=Path.Combine(dir,"runtime");
        var si=worker.StartInfo;
        si.FileName=Path.Combine(runtime,"python.exe");
        si.Arguments="-I -B -X utf8 app\\relic.py";
        si.WorkingDirectory=dir;
        si.CreateNoWindow=true;si.UseShellExecute=false;
        si.RedirectStandardInput=si.RedirectStandardOutput=true;
        si.StandardOutputEncoding=Encoding.UTF8;
        si.EnvironmentVariables["TCL_LIBRARY"]=Path.Combine(runtime,"tcl","tcl8.6");
        si.EnvironmentVariables["TK_LIBRARY"]=Path.Combine(runtime,"tcl","tk8.6");
        var menu=new ContextMenuStrip();
        menu.Items.Add("Last result",null,(s,e)=>Send("last"));
        menu.Items.Add("Capture in 2 seconds",null,(s,e)=>Send("capture"));
        pause=new ToolStripMenuItem("Pause automatic detection",null,(s,e)=>Send("toggle"));
        menu.Items.Add(pause);
        menu.Items.Add("Settings",null,(s,e)=>Send("settings"));
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("Exit",null,(s,e)=>Quit());
        icon.ContextMenuStrip=menu;
        icon.Icon=Diamond();icon.Text="Relic Advisor · Starting";
        icon.DoubleClick+=(s,e)=>Send("last");
        var handle=dispatcher.Handle;
        worker.OutputDataReceived+=(s,e)=>{
            var msg=e.Data;
            if(msg==null || stopping)return;
            dispatcher.BeginInvoke((Action)(()=>{
                if(stopping)return;
                pause.Text=msg.StartsWith("ON")?"Pause automatic detection":"Resume automatic detection";
                string tip="Relic Advisor · "+msg;
                icon.Text=tip.Substring(0,Math.Min(63,tip.Length));
            }));
        };
        worker.EnableRaisingEvents=true;
        worker.Exited+=(s,e)=>{if(!stopping)dispatcher.BeginInvoke((Action)(()=>{
            if(!stopping){MessageBox.Show("The advisor stopped. Check the runtime and data folder.","Relic Advisor");Quit();}
        }));};
        worker.Start();worker.BeginOutputReadLine();
        icon.Visible=true;
    }
    public string Status {get{return icon.Text;}}
    public int ExitStatus=-1;
    public Process Child {get{return worker;}}
    public void Send(string cmd){
        if(!stopping && !worker.HasExited)try{worker.StandardInput.WriteLine(cmd);}catch(IOException){}
    }
    public void Quit(){
        stopping=true;
        icon.Visible=false;icon.Dispose();
        if(!worker.HasExited){
            worker.StandardInput.Close();
            worker.WaitForExit(3500);
        }
        if(worker.HasExited)ExitStatus=worker.ExitCode;
        worker.Dispose();dispatcher.Dispose();ExitThread();
    }
    [STAThread] static void Main(){
        bool first;
        using(var m=new Mutex(true,@"Local\RelicAdvisorDesktopRC",out first)){
            if(!first)return;
            Application.EnableVisualStyles();
            try{Application.Run(new Tray(AppDomain.CurrentDomain.BaseDirectory));}
            catch(Exception e){MessageBox.Show(e.Message,"Relic Advisor");}
        }
    }
}
