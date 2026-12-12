"""Single-window Windows client. No local HTTP server or web view."""
import tkinter as tk
from tkinter import ttk,messagebox,filedialog,simpledialog
import threading,queue,traceback
from core import *
INK='#163346';TEAL='#087967';MUTED='#526976';BG='#f1f5f6'
def stamp(t):return time.strftime('%Y-%m-%d %H:%M',time.localtime(t))
def number(v):return f'{v:,}'
def empty(msg):return ('提示',msg)
class Desktop:
    def __init__(self,w):
        self.w=w;w.title('DiskSense · Windows 磁盘管理');w.geometry('1200x790');w.minsize(910,640)
        w.configure(bg=BG);w.option_add('*Font',('Microsoft YaHei UI',10))
        st=ttk.Style();st.theme_use('clam')
        st.configure('.',font=('Microsoft YaHei UI',10),foreground=INK,background=BG)
        st.configure('Treeview',background='white',fieldbackground='white',rowheight=31,borderwidth=0)
        st.map('Treeview',background=[('selected','#ccebe5')],foreground=[('selected',INK)])
        st.configure('Treeview.Heading',font=('Microsoft YaHei UI',10,'bold'),padding=6,background='#e4edf0',borderwidth=0)
        st.configure('TButton',padding=(11,6),background='white',borderwidth=0)
        st.map('TButton',background=[('active','#d5e9e7')])
        st.configure('Go.TButton',background=TEAL,foreground='white')
        st.map('Go.TButton',background=[('active','#0e6358'),('disabled','#72888b')])
        self.jobs=queue.Queue();self.busy=False;self.cancel=threading.Event()
        self.snapshot=load('latest.json',{});self.page='空间总览';self.pagebuttons={}
        self.session_scan=False;self.a=load('settings.json',{});self.fresh=False
        self.nav=tk.Frame(w,bg=INK,width=164);self.nav.pack(side='left',fill='y');self.nav.pack_propagate(False)
        tk.Label(self.nav,text='DiskSense',bg=INK,fg='white',font=('Microsoft YaHei UI',18,'bold')).pack(anchor='w',padx=17,pady=(26,2))
        tk.Label(self.nav,text='WINDOWS   /   4.0',bg=INK,fg='#8bdccc',font=('Segoe UI',9,'bold')).pack(anchor='w',padx=20,pady=(0,22))
        for label in ('空间总览','目录与小文件','文件复核','增长与趋势','重复文件','应用与缓存','安装清单','Codex 会话','模型与精度','工作流依赖','本地 AI','扫描设置'):
            b=tk.Button(self.nav,text=label,anchor='w',bg=INK,fg='#dae9ec',activebackground=TEAL,activeforeground='white',relief='flat',bd=0,padx=19,pady=4,command=lambda x=label:self.show(x),cursor='hand2')
            b.pack(fill='x');self.pagebuttons[label]=b
        self.message=tk.StringVar(value='已加载上次快照，操作前请重新扫描。' if self.snapshot else '请选择范围。默认 C 盘，模型库可跨盘。')
        bottom=ttk.Frame(w,padding=(16,8));bottom.pack(side='bottom',fill='x')
        self.pbar=ttk.Progressbar(bottom,length=92,mode='indeterminate');self.pbar.pack(side='right')
        ttk.Label(bottom,textvariable=self.message,foreground=MUTED).pack(side='left',fill='x',expand=True)
        self.top=ttk.Frame(w,padding=(20,15,20,8));self.top.pack(fill='x')
        self.title=ttk.Label(self.top,font=('Microsoft YaHei UI',18,'bold'));self.title.pack(side='left')
        self.go=ttk.Button(self.top,text='开始扫描',style='Go.TButton',command=self.start);self.go.pack(side='right')
        ttk.Button(self.top,text='范围设置',command=lambda:self.show('扫描设置')).pack(side='right',padx=10)
        self.subtitle=ttk.Label(w,foreground=MUTED,padding=(20,0));self.subtitle.pack(fill='x')
        self.body=ttk.Frame(w,padding=(20,10));self.body.pack(fill='both',expand=True)
        self.drive={d:tk.BooleanVar(value=d=='C:\\') for d in Studio.drives()}
        self.extra=[];self.opts={k:tk.BooleanVar(value=v) for k,v in dict(session=True,models=True,deep=False,hash_models=True,online=self.a.get("online",False)).items()}
        self.mb=tk.StringVar(value='16');self.backend=tk.StringVar(value=self.a.get('backend','自动'))
        self.roots=self.a.get('roots',list(map(str,Studio.defaults())))
        self.flows=self.a.get('flows',list(map(str,Studio.unique(Studio.flowdirs()))))
        self.searchjob=None;self.ai_text='仅发送汇总数字至本机回环地址。不会发送文件名、路径、提示词历史或对话。模型只提供建议。'
        self.show(self.page if self.snapshot else '扫描设置');self.poll()
    def worker(self,func,done,scan=False):
        if self.busy:return messagebox.showinfo('请稍候','已有任务在运行。')
        self.busy=True;self.session_scan=scan;self.cancel.clear();self.pbar.start()
        self.go.configure(text='取消扫描' if scan else '处理中',state='normal' if scan else 'disabled')
        def work():
            try:self.jobs.put(('done',done,func()))
            except Exception as e:self.jobs.put(('err',None,str(e)))
        threading.Thread(target=work,daemon=True).start()
    def poll(self):
        while not self.jobs.empty():
            k,f,v=self.jobs.get()
            if k=='msg':self.message.set(v);continue
            self.busy=False;self.session_scan=False;self.pbar.stop();self.go.configure(state='normal',text='开始扫描')
            if k=='err':self.message.set(v[:90]);messagebox.showwarning('任务未完成',v[:850])
            else:f(v)
        self.w.after(180,self.poll)
    def start(self):
        if self.busy:
            if self.session_scan:self.cancel.set();self.message.set('正在结束当前检查…')
            return
        roots=[Path(d) for d,v in self.drive.items() if v.get()]+list(map(Path,self.extra))
        if not roots and not self.opts['session'].get() and not self.opts['models'].get():return self.show('扫描设置')
        if any(not safe(p) or not p.is_dir() for p in roots):return messagebox.showwarning('路径不可用','请检查扫描路径。')
        opts={k:v.get() for k,v in self.opts.items()}
        opts.update(disks=list(map(str,Studio.unique(roots))),mb=int(self.mb.get()),roots=list(self.roots),flows=list(self.flows))
        self.fresh=False;self.message.set('准备扫描…')
        def done(data):
            self.snapshot=data;self.fresh=True;self.ai_text='已刷新。可发送下列统计至本机模型。'
            self.message.set('扫描完成。选择一行查看证据，双击可定位。');self.show('空间总览')
        self.worker(lambda:scan(opts,lambda s:self.jobs.put(('msg',None,s)),self.cancel.is_set),done,True)
    def saveopts(self):
        save('settings.json',dict(roots=self.roots,flows=self.flows,backend=self.backend.get(),online=self.opts['online'].get()))
        self.message.set('已记住模型与工作流路径、推理接口。下次默认扫描 C 盘。')
    def settings(self):
        b=self.body
        top=ttk.Frame(b);top.pack(fill='x')
        for d,v in self.drive.items():ttk.Checkbutton(top,text=d,variable=v).pack(side='left',padx=6)
        for k,t in [('session','Codex 会话'),('models','跨盘模型库'),('hash_models','模型查重')]:ttk.Checkbutton(top,text=t,variable=self.opts[k]).pack(side='left',padx=10)
        bar=ttk.Frame(b);bar.pack(fill='x',pady=8)
        ttk.Checkbutton(bar,text='对所选磁盘和目录完整查重，最小文件',variable=self.opts['deep']).pack(side='left')
        ttk.Combobox(bar,textvariable=self.mb,state='readonly',width=6,values=['0','1','4','16','64','100','512']).pack(side='left',padx=8)
        ttk.Label(bar,text='MiB   ·   0 包含所有非空文件，扫描和临时索引可能较大。').pack(side='left')
        ttk.Checkbutton(b,text='每日首次扫模型时更新公开目录（Hugging Face 的 Wan-AI、Qwen、BFL、StabilityAI、Lightricks，不发送本机清单）',variable=self.opts['online']).pack(anchor='w')
        def paths(title,values,h):
            group=ttk.Frame(b);group.pack(fill='x',pady=4)
            head=ttk.Frame(group);head.pack(fill='x')
            ttk.Label(head,text=title,font=('Microsoft YaHei UI',10,'bold')).pack(side='left')
            box=tk.Listbox(group,height=h,exportselection=False,relief='flat',bg='white',fg=INK)
            def refresh():
                box.delete(0,'end')
                for x in values:box.insert('end',x)
            def add():
                p=filedialog.askdirectory()
                if p and str(Path(p)) not in values:values.append(str(Path(p)));refresh()
            def remove():
                if box.curselection():values.pop(box.curselection()[0]);refresh()
            ttk.Button(head,text='添加目录',command=add).pack(side='right')
            ttk.Button(head,text='移出范围',command=remove).pack(side='right',padx=6)
            scroll=ttk.Scrollbar(group,command=box.yview);scroll.pack(side='right',fill='y')
            box.configure(yscrollcommand=scroll.set);box.pack(fill='x',pady=3);refresh()
        paths('额外目录   /   可取消盘符，只扫描指定文件夹',self.extra,2)
        paths('模型库   /   不受上方盘符限制',self.roots,5)
        paths('ComfyUI 工作流   /   JSON 与 API 格式',self.flows,2)
        bottom=ttk.Frame(b);bottom.pack(fill='x',pady=6)
        ttk.Button(bottom,text='记住目录',command=self.saveopts).pack(side='left')
        ttk.Button(bottom,text='导入模型对照表',command=self.catalog).pack(side='left',padx=8)
        ttk.Label(bottom,text='重新扫描时自动读取目录与对照表。').pack(side='left')
    def catalog(self):
        path=filedialog.askopenfilename(filetypes=[('JSON','*.json')])
        if not path:return
        try:
            obj=models.check_catalog(json.loads(Path(path).read_text(encoding='utf-8-sig')))
            old=load('catalog.json',{});old.update({k.lower():v for k,v in obj.items()});save('catalog.json',old)
            self.message.set('已导入对照规则，重扫后生效。')
        except Exception as e:messagebox.showerror('格式错误',str(e))
    def info(self,text):
        ttk.Label(self.body,text=text,foreground=MUTED,wraplength=max(720,self.w.winfo_width()-250)).pack(fill='x',pady=(0,7))
    def cards(self,metrics):
        f=ttk.Frame(self.body);f.pack(fill='x',pady=(0,12))
        for j,(k,v) in enumerate(metrics):
            c=tk.Frame(f,bg='white',padx=13,pady=10);c.grid(row=0,column=j,sticky='nsew',padx=(0,8))
            f.columnconfigure(j,weight=1,uniform='cards')
            tk.Label(c,text=k,fg=MUTED,bg='white').pack(anchor='w')
            tk.Label(c,text=v,bg='white',fg=TEAL,font=('Segoe UI',16,'bold')).pack(anchor='w')
    def table(self,fields,rows,actions=()):
        """Rows contain display, detail, path, item, optional numeric keys."""
        bar=ttk.Frame(self.body);bar.pack(fill='x',pady=(0,7))
        ttk.Label(bar,text='筛选  ').pack(side='left')
        q=tk.StringVar();ttk.Entry(bar,textvariable=q,width=19).pack(side='left',fill='x',expand=True)
        count=ttk.Label(bar);count.pack(side='left',padx=8)
        for title,fn in actions:ttk.Button(bar,text=title,command=fn).pack(side='left',padx=3)
        ttk.Button(bar,text='定位',command=self.locate).pack(side='left')
        area=ttk.Frame(self.body);area.pack(fill='both',expand=True)
        cols=list(map(str,range(len(fields))))
        tree=ttk.Treeview(area,show='headings',columns=cols,selectmode='browse');self.tree=tree
        sb=ttk.Scrollbar(area,command=tree.yview);sb.pack(side='right',fill='y')
        h=ttk.Scrollbar(area,orient='horizontal',command=tree.xview);h.pack(side='bottom',fill='x')
        tree.configure(yscrollcommand=sb.set,xscrollcommand=h.set);tree.pack(fill='both',expand=True)
        detail=tk.Text(self.body,height=5,bg='#e4edf0',relief='flat',fg=INK,wrap='word',padx=10,pady=6);detail.pack(fill='x',pady=(8,0))
        def explain(text):
            detail.config(state='normal');detail.delete('1.0','end');detail.insert('1.0',text);detail.config(state='disabled')
        self.rows=rows
        def select(*_):
            r=self.selected()
            if r:explain((str(r[2])+'\n' if r[2] else '')+r[1])
        tree.bind('<<TreeviewSelect>>',select);tree.bind('<Double-1>',lambda e:self.locate())
        state=[None,False];tree.tag_configure('alt',background='#f6fafb')
        def fill():
            self.searchjob=None
            if not tree.winfo_exists():return
            text=q.get().casefold().strip()
            ids=[i for i,r in enumerate(rows) if not text or text in (' '.join(map(str,r[0]))+' '+str(r[2])+' '+r[1]).casefold()]
            col,desc=state
            if col is not None:ids.sort(key=lambda i:rows[i][4].get(col,str(rows[i][0][col]).casefold()),reverse=desc)
            count.configure(text=str(len(ids))+' 项');tree.delete(*tree.get_children())
            for j,i in enumerate(ids):tree.insert('','end',iid=str(i),values=rows[i][0],tags=('alt',) if j%2 else ())
            if ids:tree.selection_set(str(ids[0]));select()
            else:explain('当前没有匹配项。')
        def sort(i):
            state[:]=[i,not state[1] if state[0]==i else True];fill()
        for i,(name,width) in enumerate(fields):
            tree.heading(str(i),text=name,command=lambda i=i:sort(i));tree.column(str(i),width=width,minwidth=60,stretch=i==0,anchor='w')
        def search(*_):
            if self.searchjob:self.w.after_cancel(self.searchjob)
            self.searchjob=self.w.after(220,fill)
        q.trace_add('write',search);fill()
    def selected(self):
        ids=self.tree.selection()
        return self.rows[int(ids[0])] if ids else None
    def usage(self):
        row=self.selected()
        if not row or not row[2]:return
        path=Path(row[2])
        self.message.set('查询当前文件占用…')
        def done(msg):
            self.message.set('占用查询完成。')
            messagebox.showinfo('Windows 当前占用',str(path)+'\n'+msg)
        self.worker(lambda:controls.consumers(path),done)
    def locate(self):
        row=self.selected()
        if not row or not row[2]:return
        p=Path(row[2])
        if not safe(p):return messagebox.showinfo('无法定位','路径已变化、受保护或不可访问。')
        subprocess.Popen([str(controls.SYSTEM.parent/'explorer.exe'),'/select,',str(p)])
    def show(self,page):
        if self.searchjob:self.w.after_cancel(self.searchjob);self.searchjob=None
        for c in self.body.winfo_children():c.destroy()
        self.page=page;self.title.configure(text=page)
        for k,b in self.pagebuttons.items():b.configure(bg=TEAL if k==page else INK)
        d=self.snapshot
        self.subtitle.configure(text=(stamp(d['now'])+'   /   '+d['proc']+'   /   点击列头排序，双击定位' if d else '首次启动，请设置范围。'))
        if page=='扫描设置':return self.settings()
        if not d:return self.info('暂无记录，点击右上角开始扫描。')
        disks=d['disks'];a=d.get('model') or {};jobs=d['jobs'];rows=[];acts=[]
        dirs=sorted([r for disk in disks for r in disk['rows']],key=lambda r:-r[1])
        def add(vals,info,path='',obj=None,sort=None):rows.append((vals,info,path,obj,sort or {}))
        if page=='空间总览':
            self.cards([('读取文件',number(sum(x['summary'][1] for x in disks))),('小文件 < 1 MiB',size(sum(x['summary'][2] for x in disks))),('重复内容',str(len(d['dupes']))+' 组'),('跨盘模型',size(sum(r['size'] for r in a.get('items',[]))))])
            self.info('目录和模型范围可能重叠。逻辑大小包含硬链接，不能相加或视为可释放空间。')
            fields=[('范围',240),('大小',128),('文件数',105),('读取失败',90),('跳过',82),('盘上空闲',120)]
            for disk in disks:
                s=disk['summary'];add([disk['root'],size(s[0]),number(s[1]),s[7],s[8],size(disk['free'])],'小于 64 KiB 的文件占 '+size(s[4])+'。跳过重解析点与云端占位文件。',disk['root'],sort={1:s[0],2:s[1],5:disk['free']})
            if a:add(['模型库',size(sum(r['size'] for r in a['items'])),len(a['items']),a['bad'],a['skip'],'跨盘'],'\n'.join(a['roots']),sort={1:sum(r['size'] for r in a['items']),2:len(a['items']),5:0})
            for r in dirs:
                if r[10] and not any(sub(r[0],x[2]) for x in rows[len(disks)+bool(a):] if x[2]):
                    add([r[8]+' · '+Path(r[0]).name,size(r[1]),number(r[2]),r[6],r[7],r[9]],r[10],r[0],sort={1:r[1],2:r[2],5:0})
                    if len(rows)>=32:break
        elif page=='目录与小文件':
            self.info('包含顶层和至少 25 MiB 或 1,000 个文件的目录，另列部分缓存。父目录包含子目录。')
            fields=[('路径',315),('总计',112),('文件数',92),('< 1 MiB',111),('小文件数',93),('最近修改',120)]
            for p,n,c,b,k,t,err,skip,label,state,note in dirs:
                add([p,size(n),number(c),size(b),number(k),date(t)],f'{label} · {state} · 读取失败 {err} · 跳过 {skip}\n{note}',p,sort={1:n,2:c,3:b,4:k,5:t})
        elif page=='文件复核':
            self.info('展示 ≥100 MiB 的文件及 ≥1 MiB 的下载残片、转储、日志与临时文件。时间只用于排序，检查占用后仍需核实用途。')
            fields=[('文件名',260),('大小',108),('修改日期',120),('位置归属',156),('复核',140)]
            for p,n,t,label,state,reason in sorted(d.get('files',[]),key=lambda x:-x[1]):
                add([Path(p).name,size(n),date(t),label,state],reason,p,sort={1:n,2:t})
        elif page=='增长与趋势':
            self.info('保留历次扫描，曲线显示最近 120 次。表内差额以同范围上次扫描为基准。进程与会话是归属线索，无法证明历史写入者。')
            self.chart(d['history'])
            fields=[('路径',300),('变化',126),('所属位置 / 任务',192),('依据',180)]
            for scope,p,n,app,reason in d['growth']:
                match=next((x for x in jobs if sub(p,x[0])),None)
                add([p,('+' if n>0 else '')+size(n),app,reason],scope+' · '+reason+'\n'+(match[5] if match else '目录归属推断，跨阈值及权限变化会造成差额。'),p,sort={1:n})
        elif page=='重复文件':
            self.info(d['dupnote']+'。相同内容仍可能被不同程序使用。系统与多硬链接文件不参与删除决策。')
            fields=[('文件名',260),('组号',66),('每份大小',114),('份数',68),('位置',285)]
            for i,(n,h,paths) in enumerate(d['dupes'],1):
                for p in paths:add([Path(p).name,i,size(n),len(paths),str(Path(p).parent)],'SHA-256  '+h+'\n'+'\n'.join(paths),p,sort={1:i,2:n,3:len(paths)})
        elif page=='应用与缓存':
            self.info('仅提供三个固定的官方工具操作，需两次核对目标。目录大小不代表回收量。若发现相关进程、链接或非默认路径，操作会取消。')
            fields=[('所属软件 / 路径',285),('大小',105),('复核状态',118),('判断依据',340)]
            for p,n,c,b,k,t,err,skip,label,state,note in dirs:
                if not note and state not in ('旧缓存候选','环境复核'):continue
                add([label+' / '+Path(p).name,size(n),state,note],note+f'\n最近修改 {date(t)} · 读取失败 {err} · 跳过 {skip}',p,sort={1:n})
            acts=[(k+' '+op,lambda k=k:self.cache(k)) for k,op in [('uv','prune'),('pip','purge'),('npm','verify')]]
        elif page=='安装清单':
            self.info('从当前用户与系统卸载注册表读取。注册表估算与扫描值分别展示，未登记路径或所在盘未扫描时显示空缺。')
            fields=[('软件',244),('版本',128),('发布者',184),('登记大小',105),('目录实测',105)]
            lookup={key(r[0]):r[1] for r in dirs}
            for name,v,p,pub,n in d.get('apps',[]):
                total=lookup.get(key(p),0) if p else 0
                add([name,v,pub,size(n) if n else '—',size(total) if total else '—'],'共享安装目录可能与其他项目重叠。请使用应用自带管理器。',p,sort={3:n,4:total})
        elif page=='Codex 会话':
            self.cards([('任务目录',len(jobs)),('关联成功',sum(bool(j[3]) for j in jobs)),('未关联',sum(not j[3] for j in jobs)),('解析失败',d['session_errors'])])
            self.info(d['index']+' · 依据工作树附件、工作目录和会话头。共享目录按最近活动计算，未查 Git 状态。')
            fields=[('任务目录',210),('大小',98),('会话数',75),('会话活动',119),('文件修改',119),('判断',178)]
            for p,n,t,c,reason,detail,last in jobs:add([Path(p).name,size(n),c,date(t),date(last),reason],reason+'\n'+detail,p,sort={1:n,2:c,3:t,4:last})
        elif page in ('模型与精度','工作流依赖'):
            if not a:return self.info('本次未启用模型扫描。')
            if page=='模型与精度':
                gpu=d.get('gpu')
                self.info(('目录更新 '+stamp(a['public']) if a.get('public') else '使用本地知识库，可在扫描设置开启公开目录更新。')+('  失败：'+', '.join(a['source_errors']) if a.get('source_errors') else ''))
                self.info((f'{gpu[0]} · 总显存 {gpu[1]} MiB · 扫描时空闲 {gpu[2]} MiB' if gpu else '未检测到 NVIDIA 显存信息')+'。换代提示来自本机文件及对照表，速度和画质以实测为准。')
                fields=[('权重 / 仓库',293),('大小',107),('命中',64),('标记',203),('类型',135)]
                for r in a['items']:
                    detail='\n'.join(r['notes']+[r['analysis'],r['url'],('SHA-256 '+r['hash'] if r['hash'] else '')]+r['graph'])
                    add([r['repo'] or r['name'],size(r['size']),len(r['refs']),' · '.join(r['tags']),r['kind']],detail,r['path'],r,{1:r['size'],2:len(r['refs'])})
                acts=[('记录实测',self.benchmark),('停用 / 恢复',self.toggle)]
            else:
                self.info(f"解析 {a['graph_count']} 份工作流，{len(a['parse_errors'])} 项未解析。未匹配可能来自外部目录、节点配置或缺少文件，不代表组件一定缺失。")
                fields=[('权重名称',277),('工作流',232),('加载节点 / 下游',315)]
                for r in a['items']:
                    for line in r['graph']:
                        parts=line.split(' · ',1)
                        add([r['name'],parts[0],parts[-1].splitlines()[0]],line,r['path'])
                for file,typ,name in a['missing']:add([name,file,'未匹配 · '+str(typ)],'在扫描范围未能按文件名匹配。')
        elif page=='本地 AI':
            self.info('仅连接 127.0.0.1。自动模式优先 Ollama，再尝试本机 OpenAI 兼容接口。建议不执行任何操作。')
            bar=ttk.Frame(self.body);bar.pack(fill='x')
            ttk.Combobox(bar,state='readonly',values=['自动','Ollama 11434','本机 8080'],textvariable=self.backend,width=20).pack(side='left')
            ttk.Button(bar,text='发送以下统计并分析',command=self.ai,style='Go.TButton').pack(side='left',padx=10)
            self.text=tk.Text(self.body,wrap='word',relief='flat',bg='white',fg=INK,padx=15,pady=12)
            self.text.pack(fill='both',expand=True,pady=10);self.text.insert('end',self.ai_text+'\n\n输入统计\n'+json.dumps(stats(d),ensure_ascii=False,indent=2));self.text.configure(state='disabled');return
        if page in ('增长与趋势','目录与小文件','文件复核','Codex 会话','重复文件','模型与精度'):acts.append(('检查占用',self.usage))
        self.table(fields,rows,acts)
    def chart(self,history):
        if not history:return
        f=ttk.Frame(self.body);f.pack(fill='x')
        sel=tk.StringVar(value=next(iter(history)))
        ttk.Combobox(f,textvariable=sel,state='readonly',values=list(history),width=16).pack(side='left',padx=(0,8))
        chart=tk.Canvas(f,height=108,bg='white',highlightthickness=0);chart.pack(side='left',fill='x',expand=True)
        def draw(*_):
            chart.delete('all');pts=history[sel.get()];values=[v for t,v in pts]
            w=max(chart.winfo_width()-48,100)
            coords=[(24+i*w/max(1,len(pts)-1),72-45*(v-min(values))/max(1,max(values)-min(values))) for i,v in enumerate(values)]
            if len(coords)>1:chart.create_line(*coords,width=2,fill=TEAL)
            for x,y in coords:chart.create_oval(x-3,y-3,x+3,y+3,fill=TEAL,outline='')
            chart.create_text(12,11,anchor='w',text=f'{len(pts)} 次扫描     {size(values[0])}    →    {size(values[-1])}    净变化 {size(values[-1]-values[0])}',fill=INK)
            for t,x,anchor in [(pts[0][0],12,'w'),(pts[-1][0],w+34,'e')]:chart.create_text(x,92,anchor=anchor,text=stamp(t),fill=MUTED)
        chart.bind('<Configure>',draw);sel.trace_add('write',draw)
    def ai(self):
        backend=self.backend.get();v=stats(self.snapshot)
        def done(s):
            self.ai_text=s;self.message.set('本地推理完成，仅供复核。');self.show('本地 AI')
        self.message.set('等待本机模型…');self.worker(lambda:controls.infer(v,backend),done)
    def cache(self,k):
        self.message.set('只读核对进程、目录和重解析点…')
        def done(plan):
            msg=' '.join(plan[0])+'\n\n'+str(plan[1])+'\n仅对以上工具的默认缓存操作。清理不能撤销，部分依赖需重新下载。'
            self.message.set('准备完毕。')
            if not messagebox.askokcancel('确认缓存范围',msg):return
            if simpledialog.askstring('确认执行','输入 '+k.upper()+' 确认执行以上命令')!=k.upper():return
            self.message.set('运行缓存工具…')
            def finish(result):
                self.message.set('工具执行结束，请重新扫描。');messagebox.showinfo('工具结果',result[-1200:] or '命令执行成功。')
            self.worker(lambda:controls.apply(k,plan),finish)
        self.worker(lambda:controls.plan(k),done)
    def benchmark(self):
        row=self.selected()
        if not row:return
        entry=simpledialog.askstring('实测记录','记录同工作流下的显存峰值、用时、效果和兼容情况。仅存本机。')
        if entry:
            bench=load('bench.json',{});bench[row[2]]=entry;save('bench.json',bench)
            row[3]['analysis']+='\n本项实测 '+entry;self.show(self.page)
    def toggle(self):
        import ops
        row=self.selected()
        if not row or self.busy:return
        if not self.fresh:return messagebox.showwarning('保护','本次启动后请先重新扫描模型库。')
        a=self.snapshot['model'];r=row[3];restore=r.get('disabled')
        if not Review.eligible(r) or (not restore and (a['parse_errors'] or a['bad'] or a['graph_count']==0 or r['graph'])):
            return messagebox.showwarning('保护','已检测引用、仓库对象、不支持的文件类型或工作流检查不完整。')
        if not messagebox.askokcancel('恢复原名' if restore else '停用模型',row[2]+'\n只变更文件后缀，不释放空间。外部应用可能受影响。'):return
        try:
            if not restore and Studio.check_flows(r,list(map(Path,self.snapshot['locations']))):raise ValueError('发现引用或工作流不可用。')
            if not restore:
                _,ev,unknown,problems=models.graph_info(list(map(Path,self.snapshot['locations'])),[r])
                if problems or ev[r['path']]:raise ValueError('工作流检查不完整或有新引用。')
            if not restore and ops.protected(Path(r['path'])):raise ValueError('受保护的目录')
            target=Review.toggle(r)
            ops.audit('恢复原名' if restore else '停用模型',target)
            r.update(path=str(target),name=target.name,disabled=not restore,tags=['已恢复' if restore else '已停用'],notes=['已变更文件名，建议重新扫描。'])
            save('latest.json',self.snapshot);self.show(self.page);self.message.set('已更名为 '+target.name)
        except Exception as e:messagebox.showwarning('已阻止',str(e))
if __name__=='__main__':
    root=tk.Tk();Desktop(root);root.mainloop()
