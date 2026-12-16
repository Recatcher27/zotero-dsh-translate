// SPDX-License-Identifier: AGPL-3.0-or-later
// Windows .NET Framework csc.exe /target:winexe /platform:x64 /codepage:65001
// /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.IO.Compression.dll
// /win32manifest:tools\Setup.manifest /resource:payload.zip,paperdata
// [/resource:payload.sha256,paperhash] [/win32icon:setup.ico] tools\Setup.cs
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: AssemblyTitle("译页 | Zotero DSH Translate")]
[assembly: AssemblyProduct("PaperTranslateDSH")]
[assembly: AssemblyVersion("1.3.2.0")]
[assembly: AssemblyFileVersion("1.3.2.0")]

namespace PaperTranslateDSH
{
    static class Program
    {
        [STAThread]
        static int Main(string[] args)
        {
            if (args.Length != 0)
            {
                // No silent install or uninstall. This mode runs an isolated test only.
                if (args[0] != "--self-test" || !(args.Length == 1 ||
                    (args.Length == 3 && args[1] == "--log"))) return 64;
                try
                {
                    using (TextWriter log = args.Length == 1 ? TextWriter.Null :
                        new StreamWriter(new FileStream(Path.GetFullPath(args[2]), FileMode.CreateNew,
                            FileAccess.Write, FileShare.Read), new UTF8Encoding(false)))
                        return new Installer(log, null).Run("self-test", "", "");
                }
                catch (Exception) { return 74; }
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainWindow());
            return 0;
        }
    }

    sealed class Installer
    {
        readonly Action<int,string> update;
        readonly TextWriter file;
        readonly List<string> lines = new List<string>();
        public string Details { get { return String.Join(Environment.NewLine, lines); } }
        public string LastMessage { get; private set; }
        public string Warning { get; private set; }

        public Installer(TextWriter log, Action<int,string> callback)
        {
            file = log;
            update = callback;
        }

        void Stage(int percent, string message)
        {
            if (update != null) update(percent, message);
        }

        void Log(string text)
        {
            if (String.IsNullOrWhiteSpace(text)) return;
            lock (lines)
            {
                LastMessage = text.Trim();
                if (lines.Count >= 120) lines.RemoveAt(0);
                lines.Add(text);
                try { file.WriteLine(text); file.Flush(); }
                catch (IOException) { Warning="日志写入失败, 请检查磁盘空间."; }
                Stage(-1, LastMessage);
            }
        }

        static string Under(string root, string path)
        {
            string full = Path.GetFullPath(path);
            if (!full.StartsWith(root.TrimEnd('\\') + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                throw new IOException("安装包中的相对路径不安全, 已停止.");
            return full;
        }

        static void CheckDirectory(string root, string directory)
        {
            if ((File.GetAttributes(directory) & FileAttributes.ReparsePoint) != 0)
                throw new IOException("临时文件夹中发现重定向目录, 已停止.");
            if (!String.Equals(root, directory, StringComparison.OrdinalIgnoreCase))
                Under(root,directory);
        }

        static void RemoveOwnDirectory(string root, string directory)
        {
            CheckDirectory(root, directory);
            foreach (string name in Directory.EnumerateFileSystemEntries(directory))
            {
                string child = Under(root, name);
                var attr = File.GetAttributes(child);
                if ((attr & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("发现目录链接, 已保留临时文件.");
                if ((attr & FileAttributes.Directory) != 0) RemoveOwnDirectory(root,child);
                else File.Delete(child);
            }
            Directory.Delete(directory, false);
        }

        void Extract(string root)
        {
            var assembly = Assembly.GetExecutingAssembly();
            using (var data = assembly.GetManifestResourceStream("paperdata"))
            {
                if (data == null) throw new InvalidDataException("安装包缺少组件, 请重新复制完整安装包.");
                using (var digest = assembly.GetManifestResourceStream("paperhash"))
                {
                    if (digest != null)
                    {
                        Stage(-1, "正在校验安装包完整性...");
                        using (var sha = SHA256.Create())
                        using (var reader = new StreamReader(digest, Encoding.ASCII))
                        {
                            var hash = BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "");
                            if (!hash.Equals(reader.ReadToEnd().Trim(), StringComparison.OrdinalIgnoreCase))
                                throw new InvalidDataException("安装包校验失败, 请重新复制完整安装包.");
                        }
                        data.Position = 0;
                    }
                }
                using (var archive = new ZipArchive(data, ZipArchiveMode.Read))
                {
                    long total = 0, files = 0;
                    foreach (var item in archive.Entries) total = checked(total + item.Length);
                    int shown = -1;
                    var safe = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                    safe.Add(root);
                    foreach (var item in archive.Entries)
                    {
                        var relative = item.FullName.Replace('/','\\');
                        if (String.IsNullOrEmpty(relative) || Path.IsPathRooted(relative) || relative.Contains(":"))
                            throw new InvalidDataException("安装包文件名无效.");
                        string[] parts = relative.Split('\\');
                        string current = root;
                        for (int i=0;i<parts.Length;i++)
                        {
                            string part = parts[i];
                            if (i+1==parts.Length && part.Length==0) break;
                            if (part.Length==0 || part.EndsWith(".") || part.EndsWith(" ") ||
                                part.IndexOfAny(Path.GetInvalidFileNameChars())>=0)
                                throw new InvalidDataException("安装包路径无效.");
                            current = Under(root, Path.Combine(current,part));
                            if (i+1<parts.Length)
                            {
                                if (safe.Add(current))
                                {
                                    Directory.CreateDirectory(current);
                                    CheckDirectory(root,current);
                                }
                            }
                            else
                            {
                                using (var input = item.Open())
                                using (var output = new FileStream(current, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                                {
                                    input.CopyTo(output);
                                    if (output.Length != item.Length) throw new InvalidDataException("组件解压不完整.");
                                }
                            }
                        }
                        files += item.Length;
                        int pct = (int)(100.0 * files / Math.Max(1L,total));
                        if (pct != shown)
                        {
                            shown = pct;
                            Stage(pct, "正在解压本机组件...  " + pct + "%");
                        }
                    }
                }
            }
        }

        static string ProfileOption(string option, string path)
        {
            if (String.IsNullOrWhiteSpace(path)) return "";
            string full = Path.GetFullPath(path);
            if (full.Contains("\"") || !Directory.Exists(full))
                throw new DirectoryNotFoundException("找不到配置目录, 请检查高级设置.");
            if (full.EndsWith("\\")) full += "\\";
            return " " + option + " \"" + full + "\"";
        }

        int Execute(string root, string command, string zotero, string dsh)
        {
            string python = Path.Combine(root, @"python\python.exe");
            if (!File.Exists(python) || !File.Exists(Path.Combine(root,"setup.py")))
                throw new FileNotFoundException("安装包缺少运行环境或安装脚本.");
            var start = new ProcessStartInfo(python,
                "-E -s -B -u -X utf8 setup.py " + command +
                ProfileOption("--zotero",zotero) + ProfileOption("--dsh",dsh))
            {
                UseShellExecute=false, WorkingDirectory=root, CreateNoWindow=true,
                RedirectStandardOutput=true, RedirectStandardError=true,
                StandardOutputEncoding=Encoding.UTF8, StandardErrorEncoding=Encoding.UTF8
            };
            using (var runner = new Process { StartInfo=start })
            {
                DataReceivedEventHandler write = (s,e) => { if (e.Data!=null) Log(e.Data); };
                runner.OutputDataReceived += write;
                runner.ErrorDataReceived += write;
                runner.Start();
                runner.BeginOutputReadLine();
                runner.BeginErrorReadLine();
                runner.WaitForExit();
                return runner.ExitCode;
            }
        }

        public int Run(string command, string zotero, string dsh)
        {
            string root = null;
            try
            {
                string temp = Path.GetFullPath(Path.GetTempPath());
                string name = Under(temp, Path.Combine(temp,"PTD-"+Guid.NewGuid().ToString("N")));
                if (Directory.Exists(name) || File.Exists(name)) throw new IOException("临时目录冲突, 请重试.");
                Directory.CreateDirectory(name);
                CheckDirectory(name,name);
                root = name;
                Extract(root);
                Stage(-1, "正在检查本机环境和配置目录...");
                return Execute(root,command,zotero,dsh);
            }
            catch (Exception e)
            {
                Log("操作未完成."+e.Message);
                return 1;
            }
            finally
            {
                if (root!=null)
                {
                    Stage(-1,"正在清理临时文件...");
                    for (int i=0;i<3 && Directory.Exists(root);i++)
                    {
                        try { RemoveOwnDirectory(root,root); }
                        catch (Exception)
                        {
                            if (i==2)
                            {
                                Warning="以下临时目录仍被占用, 可稍后清理."+root;
                                try { file.WriteLine(Warning); } catch (IOException) { }
                            }
                            else Thread.Sleep(350);
                        }
                    }
                }
            }
        }
    }

    class SetupForm : Form
    {
        protected static readonly Color Teal = Color.FromArgb(14,100,95);
        protected static readonly Color Dark = Color.FromArgb(22,44,59);
        protected static readonly Color Muted = Color.FromArgb(68,91,105);
        protected static readonly Color Pale = Color.FromArgb(239,247,246);

        protected SetupForm(string title, int width, int height)
        {
            SuspendLayout();
            Text=title;
            Font = new Font("Microsoft YaHei UI", 10F);
            ForeColor=Dark;
            BackColor=Color.White;
            FormBorderStyle=FormBorderStyle.FixedSingle;
            MaximizeBox=false;
            MinimizeBox=false;
            ShowInTaskbar=false;
            ShowIcon=false;
            StartPosition=FormStartPosition.CenterParent;
            AutoScaleDimensions = new SizeF(96,96);
            AutoScaleMode=AutoScaleMode.Dpi;
            AutoScroll=true;
            ClientSize=new Size(width,height);
        }

        protected override void OnShown(EventArgs e)
        {
            base.OnShown(e);
            Rectangle area = Screen.FromControl(this).WorkingArea;
            if (Height>area.Height || Width>area.Width)
            {
                Width = Math.Min(area.Width,Width+SystemInformation.VerticalScrollBarWidth);
                Height = Math.Min(area.Height,Height);
                Location = new Point(area.Left+(area.Width-Width)/2,area.Top+(area.Height-Height)/2);
            }
        }

        protected static T Place<T>(Control host, T item, int x, int y, int w, int h) where T:Control
        {
            item.SetBounds(x,y,w,h);
            host.Controls.Add(item);
            return item;
        }

        protected static Label Line(Control host,string title, int x,int y,int w,int h,
            Color color,float size=10, bool bold=false)
        {
            return Place(host,new Label {
                Text=title, ForeColor=color, BackColor=Color.Transparent,
                TextAlign=ContentAlignment.MiddleLeft,
                Font=new Font("Microsoft YaHei UI",size,bold ? FontStyle.Bold : FontStyle.Regular),
                AutoEllipsis=true, UseMnemonic=false
            },x,y,w,h);
        }

        protected static Button ActionButton(Control host,string title,int x,int y,int w,bool primary=false)
        {
            var b=Place(host,new Button {
                Text=title, FlatStyle=FlatStyle.Flat, UseVisualStyleBackColor=false,
                BackColor=primary ? Teal : Color.White, ForeColor=primary ? Color.White : Dark,
                Cursor=Cursors.Hand
            },x,y,w,38);
            b.FlatAppearance.BorderColor=primary ? Teal : Color.FromArgb(195,210,215);
            b.FlatAppearance.MouseOverBackColor=primary ? Color.FromArgb(9,82,77) : Pale;
            return b;
        }
    }

    sealed class ProfileDialog : SetupForm
    {
        readonly TextBox zotero;
        readonly TextBox dsh;
        public string Zotero { get { return zotero.Text.Trim(); } }
        public string Dsh { get { return dsh.Text.Trim(); } }

        public ProfileDialog(string z, string d) : base("高级设置",610,302)
        {
            Line(this,"留空时自动查找.仅在有多个配置或使用自定义路径时指定目录.",24,17,564,30,Muted);
            zotero=Profile("Zotero 配置目录 (包含 prefs.js)",z,60);
            dsh=Profile("DSH 桌面版配置目录 (包含 package.json)",d,144);
            Button reset=ActionButton(this,"恢复自动查找",24,242,132);
            reset.Click+=(s,e)=>{zotero.Clear(); dsh.Clear();};
            Button cancel=ActionButton(this,"取消",380,242,96);
            cancel.DialogResult=DialogResult.Cancel;
            CancelButton=cancel;
            Button save=ActionButton(this,"确定",490,242,96,true);
            save.Click+=(s,e)=>{
                if ((Zotero!="" && !Directory.Exists(Zotero)) || (Dsh!="" && !Directory.Exists(Dsh)))
                    MessageBox.Show(this,"找不到指定目录.请重新选择, 或清空路径以自动查找.",Text,
                        MessageBoxButtons.OK,MessageBoxIcon.Warning);
                else DialogResult=DialogResult.OK;
            };
            AcceptButton=save;
            ResumeLayout(true);
        }

        TextBox Profile(string label, string value,int y)
        {
            Line(this,label,24,y,562,26,Dark,10,true);
            var box=Place(this,new TextBox {Text=value,AccessibleName=label},24,y+38,454,28);
            var browse=ActionButton(this,"浏览...",490,y+31,96);
            browse.AccessibleName="浏览"+label;
            browse.Click+=(s,e)=>{
                using (var picker=new FolderBrowserDialog {Description=label,ShowNewFolderButton=false})
                {
                    if (Directory.Exists(box.Text)) picker.SelectedPath=box.Text;
                    if (picker.ShowDialog(this)==DialogResult.OK) box.Text=picker.SelectedPath;
                }
            };
            return box;
        }
    }

    sealed class LogDialog : SetupForm
    {
        public LogDialog(string title,string details) : base(title,648,352)
        {
            var output=Place(this,new TextBox {
                Multiline=true,ScrollBars=ScrollBars.Vertical,ReadOnly=true,Text=details,
                BackColor=Color.White,ForeColor=Dark,AccessibleName="操作日志"
            },20,20,608,254);
            var close=ActionButton(this,"关闭",528,294,100,true);
            close.DialogResult=DialogResult.OK;
            CancelButton=close;
            AcceptButton=close;
            Shown+=(s,e)=>{output.SelectionStart=output.TextLength;output.SelectionLength=0;output.ScrollToCaret();};
            ResumeLayout(true);
        }
    }

    sealed class MainWindow : SetupForm
    {
        readonly Label profile, status, info;
        readonly CheckBox onlyService;
        readonly ProgressBar progress;
        readonly Button install, uninstall, advanced, close, logs, locate;
        string zotero="", dsh="", details="";
        bool busy;

        public MainWindow() : base("译页 | Zotero DSH Translate",640,554)
        {
            StartPosition=FormStartPosition.CenterScreen;
            ShowInTaskbar=true;
            ShowIcon=true;
            Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            MinimizeBox=true;
            var header=Place(this,new Panel {BackColor=Teal},0,0,640,100);
            Line(header,"译页  |  PDF 全文翻译",28,12,402,46,Color.White,19,true);
            Line(header,"Zotero   x   DeepSeek Harness",30,56,420,28,Color.White,10.5f);
            Line(header,"1.3.2   /   Windows x64",409,35,201,30,Color.White).TextAlign=ContentAlignment.MiddleRight;
            Line(this,"安装前准备",28,114,585,32,Dark,12,true);
            Line(this,"1.  请先安装 Zotero 10 和 DeepSeek Harness 桌面版, 分别启动一次.",30,150,586,30,Muted);
            Line(this,"2.  保存工作并退出两个应用, 包括系统托盘中的 DeepSeek Harness.",30,181,586,30,Muted);
            profile=Line(this,"当前用户   -   自动查找配置目录",30,226,444,38,Dark);
            advanced=ActionButton(this,"高级设置...",492,226,118);
            advanced.Click+=(s,e)=>{
                using (var dialog=new ProfileDialog(zotero,dsh))
                {
                    if (dialog.ShowDialog(this)!=DialogResult.OK) return;
                    zotero=dialog.Zotero;
                    dsh=dialog.Dsh;
                    profile.Text=(zotero=="" && dsh=="") ? "当前用户   -   自动查找配置目录" :
                        "当前用户   -   已指定 "+(zotero=="" ? "DSH" : dsh=="" ? "Zotero" : "双端")+" 配置目录";
                }
            };
            var band=Place(this,new Panel {BackColor=Pale},30,331,580,130);
            status=Line(band,"准备就绪",18,9,544,32,Teal,11,true);
            info=Line(band,"安装双端插件和本地排版组件. 如果电脑缺少 Microsoft Visual C++ x64 运行库, 请先从微软官网安装.",18,40,544,60,Dark);
            info.TextAlign=ContentAlignment.TopLeft;
            progress=Place(band,new ProgressBar {Visible=false,MarqueeAnimationSpeed=25},20,106,540,9);
            onlyService=Place(this,new CheckBox {
                Text="仅安装本地排版服务 (通过插件市场安装两端插件时勾选)",
                AutoSize=false, UseVisualStyleBackColor=true, ForeColor=Dark
            },30,276,580,40);
            onlyService.CheckedChanged+=(s,e)=>{
                advanced.Enabled=!onlyService.Checked;
                profile.Visible=!onlyService.Checked;
                if (onlyService.Checked) {
                    status.Text="仅安装本地排版服务";
                    info.Text="保留由市场管理的 Zotero 和 DSH 插件. 两端插件需分别安装, 本程序仅部署 PDF 排版组件和配对文件.";
                } else {
                    status.Text="准备就绪";
                    info.Text="首次安装默认部署双端插件和排版服务. 更新始终沿用原安装模式.";
                }
            };
            uninstall=ActionButton(this,"卸载",30,488,86);
            uninstall.Click+=(s,e)=>{
                if (MessageBox.Show(this,"确认卸载本安装程序管理的组件? 市场安装的插件会保留.",
                    "确认卸载",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)
                    ==DialogResult.Yes) Start(true);
            };
            logs=ActionButton(this,"查看日志",129,488,108);
            logs.Visible=false;
            logs.Click+=(s,e)=>ShowLog("操作日志");
            locate=ActionButton(this,"定位 XPI",250,488,90);
            locate.Visible=false;
            locate.Click+=(s,e)=>LocateXpi();
            close=ActionButton(this,"关闭",353,488,98);
            close.Click+=(s,e)=>Close();
            CancelButton=close;
            install=ActionButton(this,"安装 / 更新",464,488,146,true);
            install.Click+=(s,e)=>Start(false);
            AcceptButton=install;
            FormClosing+=(s,e)=>{ if (busy && e.CloseReason==CloseReason.UserClosing) e.Cancel=true; };
            ResumeLayout(true);
            ActiveControl=install;
        }

        void ShowLog(string title)
        {
            using (var dialog=new LogDialog(title,details)) dialog.ShowDialog(this);
        }

        void LocateXpi()
        {
            string path=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
                @".paper-translate-dsh\app\PaperTranslateDSH.xpi");
            try
            {
                if (!File.Exists(path)) throw new FileNotFoundException("未找到插件文件, 请重新安装.");
                var start=new ProcessStartInfo(
                    Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe"),
                    "/select,\""+path+"\"") { UseShellExecute=false };
                using (Process browser=Process.Start(start)) { }
            }
            catch (Exception error)
            {
                using (var dialog=new LogDialog("无法打开插件目录",error.Message+Environment.NewLine+path))
                    dialog.ShowDialog(this);
            }
        }

        void UpdateProgress(int value,string line)
        {
            if (IsDisposed || !IsHandleCreated) return;
            BeginInvoke(new Action(()=>{
                if (!busy) return;
                progress.Style=value<0 ? ProgressBarStyle.Marquee : ProgressBarStyle.Continuous;
                if (value>=0) progress.Value=value;
                info.Text=line;
            }));
        }

        async void Start(bool removing)
        {
            if (busy) return;
            busy=true;
            install.Enabled=uninstall.Enabled=advanced.Enabled=close.Enabled=onlyService.Enabled=false;
            locate.Visible=logs.Visible=false;
            status.ForeColor=Teal;
            status.Text=removing ? "正在卸载" : "正在安装";
            info.Height=progress.Top-info.Top;
            info.Text="正在准备安装组件...";
            progress.Style=ProgressBarStyle.Marquee;
            progress.Visible=true;
            var operation=new Installer(TextWriter.Null, UpdateProgress);
            bool standalone=!removing && onlyService.Checked;
            string command=removing ? "uninstall" : standalone ? "install --service-only" : "install";
            int code=await Task.Run(()=>operation.Run(command, standalone ? "" : zotero, standalone ? "" : dsh));
            busy=false;
            progress.Visible=false;
            install.Enabled=uninstall.Enabled=close.Enabled=onlyService.Enabled=true;
            advanced.Enabled=!onlyService.Checked;
            details=operation.Details;
            if (operation.Warning!=null) details+=Environment.NewLine+operation.Warning;
            logs.Visible=details!="";
            if (code==0)
            {
                bool serviceMode=details.Contains("安装模式  仅本地服务");
                locate.Visible=!removing && !serviceMode;
                info.Height=info.Parent.Height-info.Top-info.Top/4;
                status.Text=removing ? "卸载完成" : "安装完成";
                info.Text=serviceMode ? (removing ? "本地排版服务已卸载, 已保留市场安装的两端插件." :
                    "排版服务已就绪. 请在 DSH 和 Zotero 中分别安装或启用译页, 再从 Zotero 刷新模型并保存设置.") :
                    removing ? "现在可以重新启动 Zotero 和 DeepSeek Harness." :
                    "先启动 DSH, 再到 Zotero[工具 > PDF 全文翻译 (DSH)]选择模型并保存.若无菜单, 点击[定位 XPI], 将选中的文件拖入 Zotero 的插件管理器并确认安装.";
                AcceptButton=close;
                close.Focus();
                if (operation.Warning!=null) ShowLog("请检查临时文件");
            }
            else
            {
                status.ForeColor=Color.FromArgb(159,56,16);
                status.Text=removing ? "卸载未完成" : "安装未完成";
                if (details=="") details="安装组件退出, 错误码 "+code+".请检查磁盘空间, 写入权限和安装包完整性.";
                info.Text=operation.LastMessage ?? details;
                logs.Visible=true;
                ShowLog(status.Text+"   -   请检查下方提示后重试");
            }
        }
    }
}
