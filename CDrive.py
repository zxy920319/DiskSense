import os,json,time,sys,collections
from pathlib import Path
M=1024**2
def collect(root,observe=None):
    rows=[]
    def visit(path,depth):
        # bytes, count, small bytes, small count, tiny bytes, tiny count, newest, errors, skipped
        a=[0]*9
        try:
            with os.scandir(path) as entries:
                for e in entries:
                    try:
                        s=e.stat(follow_symlinks=False)
                        if e.name=='.disksense-hold' or s.st_file_attributes & (0x400|0x1000|0x40000|0x400000):
                            a[8]+=1
                        elif e.is_dir(follow_symlinks=False):
                            b=visit(e.path,depth+1)
                            for i in (0,1,2,3,4,5,7,8):a[i]+=b[i]
                            a[6]=max(a[6],b[6])
                        elif e.is_file(follow_symlinks=False):
                            if observe:observe(e.path,s)
                            n=s.st_size
                            a[0]+=n;a[1]+=1;a[6]=max(a[6],int(s.st_mtime))
                            if n<M:a[2]+=n;a[3]+=1
                            if n<65536:a[4]+=n;a[5]+=1
                    except OSError:a[7]+=1
        except (OSError,RecursionError):a[7]+=1
        if depth<2 or a[0]>=25*M or a[1]>=1000 or a[0]>=100*M or a[1]>=3000 or (a[0]>=10*M and any(k in os.path.basename(path).lower() for k in ('cache','log','temp','crash','backup'))):
            rows.append([path,*a])
        return a
    summary=visit(root,0)
    return dict(rows=rows,summary=summary,now=time.time())

def advice():
    return {
    '/roaming/ramdisk':'先保留 · 检测到镜像目录。核对 RAM 盘挂载与启动配置，备份后再考虑迁移。',
    '/nvidia/dxcache':'可重建 · 先用 Windows 临时文件清理 DirectX 着色器缓存，再在 NVIDIA 控制面板设容量上限。首次运行可能卡顿。',
    '/workshop/content/431960':'按需退订 · 用 Wallpaper Engine 管理订阅，查看下级目录找最大作品。',
    '/documents/tencent files':'个人资料 · 在 QQ 内检查群图片、下载和聊天附件，备份需要保留的内容。',
    '/xwechat_files':'个人资料 · 使用微信存储管理，先保留聊天记录。',
    '/.hermes/models':'模型 · 核对使用中的模型和下载来源，优先迁移。',
    '/program files/unity':'软件本体 · 通过 Unity Hub 检查旧版本和不需要的平台模块。',
    '/uv/cache':'工具整理 · 关闭安装任务后用 uv cache prune，仅回收闲置项。',
    '/pip/cache':'工具整理 · 确认不需离线包后可用 pip cache purge。',
    '/npm-cache/_cacache':'工具整理 · 用 npm cache verify 核验缓存。',
    '/local/temp':'选择性清理 · 用 Windows 存储设置复核临时文件，保留下载和正在使用的内容。',
    '/default/service worker/cachestorage':'站点数据 · 按网站核对离线内容，通过浏览器设置管理。',
    '/google/chrome/user data/optguideondevicemodel':'浏览器模型 · 由 Chrome 管理，直接移除可能重新下载。',
    '/nvidia app/updateframework/ota-artifacts':'驱动更新包 · 确认更新已结束，保留必要的回退包。',
    '/comfyui-cache/download-cache':'安装缓存 · 确认安装完成且可以重新下载后再处理。',
    '/yarn/cache':'依赖缓存 · 先核实 Yarn 版本和离线需求。',
    '/.codex/worktrees':'项目 · 核对远端提交、未跟踪和忽略文件以及运行任务。不要批量删除。',
    '/$recycle.bin':'回收站 · 先确认无须恢复。'}
