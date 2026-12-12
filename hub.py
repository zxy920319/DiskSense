from app import *
import ops as o,projects as pj,services as sv
import datetime,ctypes
from PIL import Image,ImageDraw
import pystray
TOOLS=['清理预览','隔离与恢复','保护规则','操作记录','工作树','迁移与依赖','模型管理','应用复核','Docker','空间地图','巡检与告警']
def row(vals,detail='',path='',item=None,order=None):return vals,detail,str(path),item,order or {}
def confirm(title,text,word='确认'):
    return simpledialog.askstring(title,text+'\n\n输入「'+word+'」继续，取消则不执行。')==word
def icon():
    im=Image.new('RGBA',(128,128),(18,48,68,255));d=ImageDraw.Draw(im)
    d.rounded_rectangle((14,14,114,114),radius=27,fill='#0a857d')
    d.ellipse((32,32,96,96),outline='white',width=11)
    d.polygon([(57,18),(74,18),(66,66)],fill='#9ce1ca')
    d.ellipse((57,57,71,71),fill='white')
    return im

class DiskSense(Desktop):
    def __init__(self,w,testing=False):
        self.tray=None;self.monitoring=False;self.previous=set();self.testing=testing
        self.todo=[];self.dock=[];self.dockinfo='使用本机 Docker Desktop 引擎，点击刷新。';self.mark=set()
        self.statuses={};self.model_seen={};self.trees=[];self.extra_menu=False;self.tree_rows=[]
        super().__init__(w)
        self.w.title('DiskSense · Windows 磁盘管理')
        self.image=__import__('PIL.ImageTk',fromlist=['PhotoImage']).PhotoImage(icon());w.iconphoto(True,self.image)
        self.primary=list(self.pagebuttons)
        for label in TOOLS:
            self.pagebuttons[label]=tk.Button(self.nav,text=label,anchor='w',bg=INK,fg='#dae9ec',activebackground=TEAL,activeforeground='white',relief='flat',bd=0,padx=19,pady=5,command=lambda x=label:self.show(x),cursor='hand2')
        self.menu_button=ttk.Button(self.top,text='管理中心',style='Go.TButton',command=self.switch);self.menu_button.pack(side='right',padx=5)
        ttk.Button(self.top,text='托盘',command=self.minimize).pack(side='right')
        self.nav_order(False)
        self.w.protocol('WM_DELETE_WINDOW',self.quit)
        self.next_sample=0;self.next_alert=0;self.next_poll=0;self.notifications=queue.Queue()
        if not testing:self.w.after(3000,self.tick)
    def nav_order(self,extra):
        self.extra_menu=extra
        for b in self.pagebuttons.values():b.pack_forget()
        for k in (TOOLS if extra else self.primary):self.pagebuttons[k].pack(fill='x')
        self.menu_button.configure(text='返回分析' if extra else '管理中心')
    def switch(self):self.show('空间总览' if self.extra_menu else '清理预览')
    def show(self,page):
        if hasattr(self,'primary') and self.extra_menu!=(page in TOOLS):self.nav_order(page in TOOLS)
        if page not in TOOLS:return super().show(page)
        if self.searchjob:self.w.after_cancel(self.searchjob);self.searchjob=None
        for c in self.body.winfo_children():c.destroy()
        self.page=page;self.title.configure(text=page)
        for k,b in self.pagebuttons.items():b.configure(bg=TEAL if k==page else INK)
        self.subtitle.configure(text='管理中心    /    本机操作    ·    修改前核对范围，关键操作写入日志')
        (self.clean_page,self.vault_page,self.rules_page,self.log_page,self.git_page,self.move_page,self.model_page,self.apps_page,self.docker_page,self.map_page,self.schedule)[TOOLS.index(page)]()
    def task(self,action,func,after=None,subject=''):
        if self.busy:return
        self.message.set(action+'…')
        def work():
            try:return func()
            except Exception as e:o.audit(action+'失败',subject,str(e)[:320]);raise
        def done(v):
            self.message.set(action+'完成')
            if after:after(v)
            elif isinstance(v,str):messagebox.showinfo(action,v[:1800])
        self.worker(work,done)
    def buttons(self,actions):
        bar=ttk.Frame(self.body);bar.pack(fill='x',pady=5)
        for title,fn in actions:ttk.Button(bar,text=title,command=fn).pack(side='left',padx=(0,5))
    def clean_page(self):
        self.info('扫描用户 Temp 和白名单。低风险仅含 30 天未改的 .tmp。单击首列或按空格勾选；隔离保留原盘空间，永久清理才回收空间。')
        def fill(v):
            self.todo=v;self.mark.clear();self.show('清理预览')
        self.buttons([('查找候选',lambda:self.task('扫描缓存',o.candidates,fill)),('闲置会话缓存',lambda:self.task('核验会话',lambda:pj.session_cleanup(self.snapshot),fill) if self.snapshot.get('jobs') else self.show('扫描设置')),('勾选低风险',self.marklow),('隔离所选',lambda:self.execute(False)),('清理低风险',lambda:self.execute(True))])
        self.summary=tk.StringVar()
        ttk.Label(self.body,textvariable=self.summary,foreground=TEAL).pack(anchor='w',pady=3)
        rows=[row(['☑' if t['p'] in self.mark else '☐',t['kind'],size(t['allocated']),size(t['bytes']),t['p']],'点击首列切换。操作前将再次比对文件身份、时间和占用。',t['p'],t,{2:t['allocated'],3:t['bytes']}) for t in self.todo]
        self.table([('选择',70),('类别',116),('磁盘占用',120),('逻辑大小',120),('路径',425)],rows)
        self.tree.column('0',stretch=False);self.tree.column('4',stretch=True)
        def flip(e):
            if e.keysym=='space':iid=next(iter(self.tree.selection()),'')
            else:
                if self.tree.identify_column(e.x)!='#1':return
                iid=self.tree.identify_row(e.y)
            if iid:
                p=self.todo[int(iid)]['p']
                self.mark.symmetric_difference_update({p})
                self.tree.set(iid,'0','☑' if p in self.mark else '☐')
                self.rows[int(iid)][0][0]=self.tree.set(iid,'0');self.update_preview()
        self.tree.bind('<Button-1>',flip,add='+');self.tree.bind('<space>',flip);self.update_preview()
    def update_preview(self):
        ts=[x for x in self.todo if x['p'] in self.mark]
        self.summary.set(f'已选 {len(ts)} 项    ·    预计永久清除可回收 {size(sum(t["allocated"] for t in ts))}    ·    隔离立即回收 0 B')
    def marklow(self):
        self.mark={t['p'] for t in self.todo if t['kind']=='低风险'};self.show('清理预览')
    def execute(self,purge):
        ts=[x for x in self.todo if (x['kind']=='低风险' if purge else x['p'] in self.mark)]
        if not ts:return messagebox.showinfo('没有目标','请先查找候选。')
        if purge:self.marklow()
        name='永久清理全部低风险项' if purge else '隔离所选'
        msg=f'{name}，共 {len(ts)} 个。磁盘占用 {size(sum(x["allocated"] for x in ts))}。\n'+'\n'.join(x['p'] for x in ts[:5])
        if purge:msg+='\n将永久删除，不经过回收站。'
        if not confirm(name,msg,'清理' if purge else '隔离'):return
        def done(msg):
            self.todo=[];self.mark.clear();self.show('隔离与恢复');messagebox.showinfo(name,msg)
        self.task(name,lambda:o.low_cleanup(ts) if purge else o.batch(ts),done)
    def vault_page(self):
        current=o.vault()
        self.info('隔离文件在原路径旁的 .disksense-hold 目录，默认不自动过期。可恢复到原路径，或在复核后永久清除。已清除模型只有登记了可下载来源才能重下。')
        rows=[row([Path(x['path']).name,x['state'],size(x['allocated']),stamp(x['t']),x['kind']],x['hash']+'\n'+x['source'],x['path'],x,{2:x['allocated']}) for x in current]
        self.table([('原名',248),('状态',96),('占用',110),('登记时间',166),('类别',90)],rows,[('恢复原位',lambda:self.vault_action(0)),('永久清除',lambda:self.vault_action(1)),('重新下载',lambda:self.vault_action(2))])
    def vault_action(self,mode):
        r=self.selected()
        if not r:return
        x=r[3];act=['恢复原位','永久清除','重新下载'][mode]
        if mode==2 and (x['state']!='已清除' or x['kind']!='模型'):return messagebox.showinfo('提示','仅支持已清除且登记了来源的模型。')
        if not confirm(act,act+' '+x['path']+'\n'+size(x['allocated'])+('\n'+x['source'] if mode==2 else '')):return
        self.task(act,lambda:sv.download(x) if mode==2 else o.release(x['id'],bool(mode)),lambda _:self.show('隔离与恢复'),x['path'])
    def rules_page(self):
        self.info('保护优先。白名单只扩大临时文件检查范围，不放宽类型或年龄限制。排除规则作用于清理候选。原有报告仍显示所有目录。')
        def change(how):
            p=filedialog.askdirectory() if how!='移除' else (self.selected() or [0,0,''])[2]
            if p and messagebox.askokcancel(how,p):
                try:o.rule(p,how);self.show(self.page)
                except Exception as e:messagebox.showwarning('无法设置',str(e))
        self.table([('目录',530),('规则',150)],[row([r['path'],r['rule']],r['rule'],r['path']) for r in o.rules()],[(k,lambda k=k:change(k)) for k in ('保护','白名单','排除','移除')])
    def log_page(self):
        rows=[row([stamp(x['t']),x['act'],x['path'],x['note'][:90]],x['note'],x['path']) for x in o.sql('select * from log order by t desc limit 2000')]
        self.table([('本地时间',175),('操作',140),('位置',290),('记录',245)],rows)
    def git_page(self):
        self.info('仅在你选定并信任的工作树查询远端。HEAD 必须等于跟踪分支远端尖端；不 pull，不要求已合并。已登记的项目在启用巡检后，闲置 30 天才会尝试回收。')
        armed=o.pref('armed',{})
        paths=set(self.trees)|{Path(v['path']) for v in armed.values()}
        for p,*_ in self.snapshot.get('jobs',[]):
            if sub(p,W):
                try:paths.update(pj.linked(p))
                except OSError:pass
        rows=[row([p.parent.name+' / '+p.name,'已登记' if key(p) in armed else '未登记',self.statuses.get(str(p),'待核验')],str(armed.get(key(p),{})),p,p) for p in sorted(paths)]
        self.buttons([(k,lambda k=k:self.git_action(k)) for k in ('添加路径','核验远端','登记自动回收','取消登记','立即回收','迁移工作树','检查失效登记')])
        self.table([('工作树',315),('自动回收',105),('检查结果',375)],rows)
    def git_action(self,k):
        if k=='添加路径':
            x=filedialog.askdirectory()
            if x:self.trees.append(Path(x));self.show('工作树')
            return
        r=self.selected()
        if not r:return
        p=r[3]
        if k=='取消登记':pj.forget(p);self.show('工作树');return
        if not messagebox.askokcancel('可信项目核验',str(p)+'\n将调用 Git 并查询已配置的远端。只对你信任的仓库继续。'):return
        def first(x):
            self.statuses[str(p)]=x['branch']+' · 已推送 '+x['head'][:12];self.show('工作树')
            if k=='核验远端':return
            if k=='检查失效登记':
                main=x['main']
                def dry_done(txt):
                    if not txt:return messagebox.showinfo('Git 清理','没有超过 30 天的失效登记。')
                    if confirm('Git worktree prune',main+'\\n确认没有临时离线的工作树。将只清除 30 天前失效的 Git 管理记录。\\n'+txt[:900],'PRUNE'):
                        self.task('清除失效登记',lambda:pj.prune(main,txt))
                self.task('预览失效记录',lambda:pj.prune(main),dry_done)
                return
            if k=='迁移工作树':
                folder=filedialog.askdirectory()
                if not folder:return
                dest=Path(folder)/p.name
                if confirm(k,str(p)+' → '+str(dest)+'\n更新 Git 工作树登记，Codex 旧路径可能失效。'):
                    self.task(k,lambda:pj.migrate_tree(p,dest))
                return
            if k=='登记自动回收' and not sub(p,W):return messagebox.showwarning('限制','自动回收仅限 Codex 目录内已核验的工作树。')
            if not confirm(k,str(p)+'\n'+x['head']+'\n'+('之后仅在 30 天无活动且审核仍通过时移除本地工作树。' if k=='登记自动回收' else '请确认任务已完成。移除本地工作树，保留分支。')):return
            def done(v):
                if k=='立即回收':self.trees=[v for v in self.trees if v!=p]
                self.show('工作树')
            self.task(k,lambda:pj.enroll(p) if k=='登记自动回收' else pj.recycle(x),done,p)
        self.task('检查工作树',lambda:pj.inspect_tree(p),first,p)
    def move_page(self):
        self.info('依赖导入适用于可信的新工作树。pnpm 复用同盘内容库，uv 用同盘缓存。原锁文件保留，不自动执行安装脚本。缓存迁移会复制、逐文件校验、切换目录联接并保留原目录备份。')
        self.buttons([('导入 pnpm',lambda:self.dep('pnpm')),('建立 uv 环境',lambda:self.dep('uv')),('移动 Git 工作树',lambda:self.show('工作树')),('迁移选中缓存',self.move_cache)])
        paths=[L/'uv/cache',L/'pip/Cache',L/'npm-cache',H/'.cache/huggingface']
        self.table([('缓存目录',530),('状态',160)],[row([str(p),'可检查' if safe(p) else '不存在或已重定向'],'关闭相关任务再继续。共享链接、凭据文件或占用会阻止切换。',p,p) for p in paths])
    def dep(self,kind):
        folder=filedialog.askdirectory()
        if not folder:return
        try:msg=pj.deps(Path(folder),kind)
        except Exception as e:return messagebox.showwarning('无法导入',str(e))
        if confirm('可信项目',folder+'\n会联网解析依赖并新建环境或锁文件。只在可信的新工作树运行。\n'+msg):
            self.task('导入依赖',lambda:pj.deps(Path(folder),kind,True))
    def move_cache(self):
        r=self.selected()
        if not r:return
        p=r[3];x=filedialog.askdirectory()
        if not x:return
        dest=Path(x)/(p.parent.name+'-'+p.name)
        if confirm('切换缓存',str(p)+' → '+str(dest)+'\n请先关闭相关软件。保留原目录备份，暂不释放空间。'):
            self.task('迁移缓存',lambda:pj.cache_copy(p,dest))

    def model_page(self):
        a=self.snapshot.get('model') or {}
        self.info('使用计数来自观察期间新增的文件打开或内存映射，短暂加载可能漏记。公开来源只支持可校验的单文件权重。'+sv.gpuinfo())
        usage=o.pref('usage',{});sources=o.pref('sources',{})
        rows=[]
        for r in a.get('items',[]):
            hit=usage.get(key(r['path']),{});src=sources.get(key(r['path']),{})
            detail=sv.compatibility(r,self.snapshot.get('gpu'))+'\n'+r['analysis']+'\n'+src.get('url','未登记来源')+'\n'+'\n'.join(r['notes'])
            rows.append(row([r['name'],size(r['size']),hit.get('count',0),date(hit.get('last')),('已登记' if src else '—'),' · '.join(r['tags'])],detail,r['path'],r,{1:r['size'],2:hit.get('count',0),3:hit.get('last',0)}))
        self.buttons([('观测一次',self.sample),('更新发布目录',self.refresh_models),('登记来源',self.register),('隔离模型',self.hold_model),('恢复中心',lambda:self.show('隔离与恢复'))])
        self.table([('模型文件',285),('大小',100),('观测次数',94),('最近观测',126),('来源',84),('建议',165)],rows)
    def refresh_models(self):
        if not messagebox.askokcancel('更新目录','查询五个公开 Hugging Face 发布方，不提交本机模型名。'):return
        def done(v):
            new,errs=v
            data=load('public.json',{});data.setdefault('sources',{}).update(new)
            if new:data['stamp']=time.time()
            data['errors']=errs;save('public.json',data)
            for r in (self.snapshot.get('model') or {}).get('items',[]):
                lines=models.public_matches(r,data['sources'])
                if lines:
                    if '换代提醒' not in r['tags']:r['tags'].append('换代提醒')
                    for line in lines:
                        if line not in r['analysis']:r['analysis']+='\n'+line
            self.message.set(f'已更新 {len(new)} 个发布方，失败 {len(errs)} 个。')
            self.show('模型管理')
        self.task('更新模型目录',models.update_sources,done)
    def sample(self):
        items=(self.snapshot.get('model') or {}).get('items',[])
        def done(v):
            self.previous,denied=v;self.message.set(f'已观测 {len(self.previous)} 个模型，{denied} 个进程无法完整读取。')
            self.show('模型管理')
        self.task('观测模型',lambda:sv.observe(items,self.previous),done)
    def register(self):
        row=self.selected()
        if not row:return
        r=row[3];p=Path(r['path'])
        if r['blob'] or r['repo'] or r['part'] or p.suffix.lower() not in ('.safetensors','.gguf','.onnx'):return messagebox.showwarning('保护','只支持独立权重，仓库与组件请使用原软件管理。')
        url=simpledialog.askstring('登记公开来源','请填写完整直链，建议固定提交号。不可含密钥。\nhttps://huggingface.co/组织/仓库/resolve/提交号/文件')
        if not url:return
        def work():
            sv.source_url(url);sig=o.proof(p);digest=o.sha(p)
            if sig!=o.proof(p):raise ValueError('校验时文件变化')
            sources=o.pref('sources',{});sources[key(p)]={'sha':digest,'url':url}
            o.setting('sources',sources);o.audit('登记模型',p,digest)
        self.task('记录 SHA-256',work,lambda _:self.show('模型管理'))
    def hold_model(self):
        row=self.selected()
        if not row:return
        a=self.snapshot['model'];r=row[3];src=o.pref('sources',{}).get(key(r['path']))
        if not self.fresh or not src or not Review.eligible(r) or r['disabled'] or a['parse_errors'] or a['bad'] or r['graph'] or not a['graph_count']:
            return messagebox.showwarning('保护','需要本次新扫描、完整工作流检查、独立未引用的模型及已登记的来源。')
        if not confirm('隔离模型',r['path']+'\n尚未检查外部脚本。隔离不会立刻释放空间。公开来源以后可能失效。'):return
        def work():
            folders=list(map(Path,self.snapshot['locations']))
            if Studio.check_flows(r,folders) or models.graph_info(folders,[r])[3]:raise ValueError('发现潜在引用或无法检查')
            return o.hold(o.ticket(r['path'],'模型',src))
        self.task('模型隔离',work,lambda _:self.show('隔离与恢复'))
    def apps_page(self):
        self.info('安装路径缺失、长期未观测、旧目录未匹配都是复核线索。便携应用和共享数据可能没有卸载登记。此处不直接删除。')
        rows=[row([name,size(n),date(t),s],s,p,None,{1:n,2:t}) for name,p,n,t,s in sv.app_review(self.snapshot)]
        self.table([('应用 / 目录',260),('大小',120),('活动证据',134),('判断',308)],rows,[('系统卸载界面',lambda:os.startfile('ms-settings:appsfeatures'))])
    def docker_page(self):
        self.info(self.dockinfo[:680]+'  ·  不会自动启动 Docker Desktop。')
        rows=[row([kind,name,n,s,desc],identity,'',x) for x in self.dock for kind,identity,name,n,s,desc in [x]]
        self.table([('类型',96),('名称',330),('大小',133),('状态',120),('详情',190)],rows,[('刷新',self.refresh_docker),('移除所选',self.docker_delete),('旧构建缓存',self.docker_build)])
    def refresh_docker(self):
        def done(result):
            self.dock,self.dockinfo=result;self.show('Docker')
        self.task('读取 Docker',sv.docker_rows,done)
    def docker_delete(self):
        r=self.selected()
        if not r:return
        x=r[3]
        if confirm('永久移除',x[0]+' '+x[2]+'\n'+x[1]+'\n不可撤销，卷可能包含数据库。请先备份。','REMOVE'):
            self.task('移除 Docker 对象',lambda:sv.docker_remove(x),lambda _:self.refresh_docker())
    def docker_build(self):
        if confirm('构建缓存','清理超过 720 小时未使用的 Docker 构建缓存，后续可能重新构建。','PRUNE'):
            self.task('构建缓存整理',sv.docker_build,lambda _:self.refresh_docker())
    def map_page(self):
        disks=self.snapshot.get('disks',[])
        if not disks:return self.info('请先扫描至少一个磁盘。')
        self.info('面积代表逻辑大小。点击色块进入目录，右键返回上层。未展开包含直属文件和小目录。')
        bar=ttk.Frame(self.body);bar.pack(fill='x')
        select=tk.StringVar(value=disks[0]['root']);pos=[]
        ttk.Combobox(bar,textvariable=select,values=[d['root'] for d in disks],state='readonly',width=18).pack(side='left')
        title=tk.StringVar();ttk.Label(bar,textvariable=title).pack(side='left',padx=8)
        canvas=tk.Canvas(self.body,bg='white',highlightthickness=0);canvas.pack(fill='both',expand=True,pady=8)
        tip=tk.StringVar();ttk.Label(self.body,textvariable=tip).pack(anchor='w')
        colors=['#12685f','#276580','#835939','#465e88','#346953','#765779','#1d787c','#59697c']
        def enter(p):pos.append(p);draw()
        def back(*_):
            if len(pos)>1:pos.pop();draw()
        def draw(*_):
            canvas.delete('all')
            if not pos:return
            p=pos[-1];items=next(d['rows'] for d in disks if d['root']==select.get())
            total=next(r[1] for r in items if r[0]==p)
            groups=collections.Counter()
            for r in items:
                x=Path(r[0])
                if x.parent==Path(p) and r[1]:groups[str(x)]=r[1]
            pairs=groups.most_common(65);other=total-sum(n for path,n in pairs)
            if other>0:pairs.append(('',other))
            title.set(p[:68]+'    '+size(total))
            def tile(items,x,y,w,h):
                if not items or w<=2 or h<=2:return
                if len(items)>1:
                    n=sum(m for _,m in items);k=1;left=items[0][1]
                    while k<len(items)-1 and left<n*.5:left+=items[k][1];k+=1
                    f=left/n
                    if w>=h:tile(items[:k],x,y,w*f,h);tile(items[k:],x+w*f,y,w*(1-f),h)
                    else:tile(items[:k],x,y,w,h*f);tile(items[k:],x,y+h*f,w,h*(1-f))
                    return
                path,n=items[0];tag='b'+str(pairs.index(items[0]));text=Path(path).name if path else '未展开'
                canvas.create_rectangle(x+1,y+1,x+w-1,y+h-1,fill=colors[pairs.index(items[0])%len(colors)] if path else '#50626d',outline='',tags=tag)
                if w>74 and h>44:canvas.create_text(x+9,y+7,text=text[:max(3,int(w/14)-1)]+'\n'+size(n),anchor='nw',fill='white',tags=tag)
                canvas.tag_bind(tag,'<Enter>',lambda e:tip.set((path or p+' / 未展开')+'  '+size(n)))
                if path:canvas.tag_bind(tag,'<Button-1>',lambda e:enter(path))
            tile(pairs,0,0,canvas.winfo_width(),canvas.winfo_height())
        def reset(*_):pos.clear();enter(select.get())
        ttk.Button(bar,text='上层',command=back).pack(side='right')
        canvas.bind('<Configure>',draw);canvas.bind('<Button-3>',back);select.trace_add('write',reset);reset()
    def schedule(self):
        self.info('启用后在本程序运行期间执行。每日巡检会扫描 C 盘、会话和已保存的模型目录，生成日、周、月报。自动回收仅针对已登记并核验的工作树。')
        prefs={}
        for name,title in [('daily','每天定时扫描及检查已登记工作树'),('monitor','每两分钟记录模型文件使用与应用活动'),('alerts','监测 C 盘可用空间和 24 小时增长'),('auto_sessions','定时扫描后隔离 7 天闲置会话的可重建 Python 缓存'),('expiry','每日永久清除已隔离满 30 天的文件'),('startup','Windows 登录时启动到托盘')]:
            prefs[name]=tk.BooleanVar(value=o.pref(name,False));ttk.Checkbutton(self.body,text=title,variable=prefs[name]).pack(anchor='w',pady=4)
        values={}
        for k,title,default in [('hour','每天整点（0–23，本地时间）',10),('limit','低于以下可用空间提醒（GiB）',100),('delta','一天内空间减少提醒（GiB）',20)]:
            f=ttk.Frame(self.body);f.pack(fill='x',pady=3)
            ttk.Label(f,text=title,width=34).pack(side='left')
            values[k]=tk.StringVar(value=str(o.pref(k,default)));ttk.Entry(f,textvariable=values[k],width=9).pack(side='left')
        def apply():
            try:
                opts={k:int(v.get()) for k,v in values.items()}
                if not 0<=opts['hour']<=23 or min(opts['limit'],opts['delta'])<1:raise ValueError('无效时间或容量')
                opts.update({k:v.get() for k,v in prefs.items()})
                if any(opts[k] and not o.pref(k,False) for k in ('expiry','auto_sessions','startup','daily')):
                    if not confirm('保存巡检','启用下列选项。请核对上方选择，已过期的隔离文件在启用到期清除后可能立即永久删除。\n'+', '.join(k for k in prefs if opts[k]),'启用'):return
                if opts['startup']!=o.pref('startup',False):sv.startup(opts['startup'])
                for k,v in opts.items():o.setting(k,v)
                o.audit('巡检设置','',opts);self.next_alert=0;self.message.set('已保存巡检设置。')
            except Exception as e:messagebox.showerror('未保存',str(e))
        def reports_dir():
            p=DATA/'reports';p.mkdir(parents=True,exist_ok=True);os.startfile(str(p))
        self.buttons([('保存设置',apply),('立即生成报表',lambda:self.report()),('打开报表目录',reports_dir),('缩到托盘',self.minimize)])
        self.info('日程错过后在当天首次启动时补跑。关闭窗口会退出，需后台监控时使用托盘。')
    def report(self):
        if not self.snapshot:return self.show('扫描设置')
        self.message.set('已生成日、周、月报 '+sv.reports(self.snapshot)[0])
    def notify(self,msg):
        self.message.set(msg);o.audit('提醒','C:',msg)
        if self.tray:
            try:self.tray.notify(msg,'DiskSense')
            except Exception:pass
        else:messagebox.showwarning('DiskSense',msg)
    def tick(self):
        self.w.after(1200,self.tick)
        while not self.notifications.empty():
            event=self.notifications.get()
            if event=='show':self.w.deiconify();self.w.lift()
            elif event=='exit':self.quit();return
            elif event=='scan' and not self.busy:self.start()
        if self.busy:return
        now=time.time();today=str(datetime.date.today())
        if now<self.next_poll:return
        self.next_poll=now+45
        if o.pref('alerts',False) and now>=self.next_alert:
            self.next_alert=now+600
            notes=sv.checkspace()
            if notes and now-o.pref('last_alert',0)>3600:
                o.setting('last_alert',now);self.notify('；'.join(notes))
        if o.pref('expiry',False) and o.pref('purged')!=today:
            self.task('到期复核',o.expire,lambda _:o.setting('purged',today));return
        if o.pref('daily',False) and time.localtime().tm_hour>=o.pref('hour',10) and o.pref('ran')!=today:
            opts=dict(disks=['C:\\'],models=bool(Studio.unique(list(map(Path,self.roots)))),hash_models=False,session=True,online=self.opts['online'].get(),deep=False,mb=16,flows=list(self.flows),roots=list(self.roots))
            def work():
                d=scan(opts,lambda x:None,lambda:False);sv.reports(d);pj.automatic(d);return d
            def done(d):
                self.snapshot=d;self.fresh=True;self.show('空间总览');o.audit('巡检完成','C:',today)
            o.setting('ran',today);self.task('定时扫描',work,done);return
        if o.pref('monitor',False) and now>=self.next_sample and not self.monitoring:
            self.monitoring=True;self.next_sample=now+120
            items=(self.snapshot.get('model') or {}).get('items',[])
            def sample():
                try:self.previous,_=sv.observe(items,self.previous)
                except Exception as e:o.audit('使用观测失败','',str(e))
                finally:self.monitoring=False
            threading.Thread(target=sample,daemon=True).start()
    def minimize(self):
        if not self.tray:
            menu=pystray.Menu(pystray.MenuItem('打开DiskSense',lambda:self.notifications.put('show'),default=True),pystray.MenuItem('按当前设置扫描',lambda:self.notifications.put('scan')),pystray.MenuItem('退出',lambda:self.notifications.put('exit')))
            self.tray=pystray.Icon('DiskSense',icon(),'DiskSense',menu)
            def run():
                try:self.tray.run()
                except Exception:self.notifications.put('show');self.tray=None
            threading.Thread(target=run,daemon=True).start()
        self.w.withdraw()
    def quit(self):
        if self.busy:return messagebox.showinfo('工作进行中','请等当前操作完成再退出。')
        if self.tray:self.tray.stop()
        self.w.destroy()

