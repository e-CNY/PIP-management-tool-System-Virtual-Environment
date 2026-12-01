# -*- coding: utf-8 -*-
"""
PIP 管理工具 ｜ 系统 + 虚拟环境 + 依赖检测并安装（单文件版）
============================================================
先安装Python（记得勾选 tcl/tk and IDLE）：https://www.python.org/downloads/

依赖检测原理：用 ast 静态解析目标目录所有 *.py 的 import（只解析、不执行），
剔除标准库 / 本地模块 / 已安装的库，再做常见 import 名 -> pip 包名映射，
列出「已安装 / 缺失」两组，点「是」即可逐个 pip 安装，点「否」则不装。
"""
import tkinter as tk
from tkinter import ttk, scrolledtext, filedialog, simpledialog
import subprocess
import sys
import os
import ast
import threading
import webbrowser

TSINGHUA_SOURCE = "https://pypi.tuna.tsinghua.edu.cn/simple"
URL_HOME = "https://www.bilibili.com/video/BV1y6hx6fEfU"     # 视频演示链接
URL_HELP = "https://github.com/e-CNY/PIP-management-tool-System-Virtual-Environment/blob/main/README.md"     # 使用说明链接

# ========== 依赖检测相关常量（可直接改） ==========
# 扫描目录时跳过的自身/探测器文件
SCAN_EXCLUDE = {"pip_tool.py", "dep_probe.py"}
# 常见 import 名 -> pip 包名（未列出的按原名安装；置空字符串表示跳过）
PKG_MAP = {
    "yaml": "pyyaml", "cv2": "opencv-python", "PIL": "pillow",
    "OpenSSL": "pyopenssl", "bs4": "beautifulsoup4", "dateutil": "python-dateutil",
    "dotenv": "python-dotenv", "sklearn": "scikit-learn", "skimage": "scikit-image",
    "mpl_toolkits": "matplotlib", "serial": "pyserial", "Crypto": "pycryptodome",
    "wx": "wxPython", "gi": "PyGObject", "win32com": "pywin32", "win32": "pywin32",
    "tkinter": "", "sqlite3": "", "_tkinter": "", "test": "",
}
# 判断某目录是否像虚拟环境/第三方库目录，用于跳过扫描
DIRS_HINT = ("site-packages", "dist-packages", ".venv", "venv", "env", "__pycache__", ".git")
LIBS_HINT = ("pip", "setuptools", "wheel")
# ========================================================

# 保存最近一次扫描得到的缺失包列表（供「是」按钮安装）
_last_missing = []


# ========== 链接打开函数 ==========
def open_home(event):
    webbrowser.open(URL_HOME)

def open_help(event):
    webbrowser.open(URL_HELP)
# ==========================================================

def log_print(msg):
    log_box.insert(tk.END, msg + "\n")
    log_box.see(tk.END)
    root.update()

def get_venv_python(venv_path):
    if not venv_path or not os.path.exists(venv_path):
        return None
    if sys.platform.startswith("win"):
        py_path = os.path.join(venv_path, "Scripts", "python.exe")
    else:
        py_path = os.path.join(venv_path, "bin", "python")
    if os.path.exists(py_path):
        return py_path
    return None


# ====================== 依赖探测（内联，替代 dep_probe.py） ======================
def _stdlib_set():
    s = getattr(sys, "stdlib_module_names", None)
    if s:
        return set(s)
    try:
        import sysconfig
        d = sysconfig.get_path("stdlib")
        return set(os.path.splitext(f)[0] for f in os.listdir(d)
                   if f.endswith((".py", ".so", ".pyd")))
    except Exception:
        return set()


def _local_modules(directory):
    mods = set()
    try:
        for f in os.listdir(directory):
            if f.endswith(".py"):
                mods.add(os.path.splitext(f)[0])
            if os.path.isdir(os.path.join(directory, f)) and \
               os.path.exists(os.path.join(directory, f, "__init__.py")):
                mods.add(f)
    except OSError:
        pass
    return mods


def _installed_set():
    names = set()
    try:
        import importlib.metadata as m
        for d in m.distributions():
            names.add((d.metadata["Name"] or "").lower().replace("-", "_"))
            try:
                for t in (d.read_text("top_level.txt") or "").split():
                    names.add(t.strip().lower())
            except Exception:
                pass
    except Exception:
        pass
    names |= set(getattr(sys, "stdlib_module_names", set()))
    return names


def probe_directory(directory, exclude=None):
    """扫描 directory 下所有 .py 的 import，返回 (files, have, missing)。
    have / missing 均为 [(import名, pip包名)]；只解析不执行。"""
    exclude = exclude or SCAN_EXCLUDE
    std = _stdlib_set()
    local = _local_modules(directory)
    inst = _installed_set()

    files = sorted(f for f in os.listdir(directory)
                   if f.endswith(".py") and f not in exclude
                   and not f.startswith("."))

    mods = set()
    for fn in files:
        try:
            with open(os.path.join(directory, fn), encoding="utf-8", errors="ignore") as f:
                tree = ast.parse(f.read(), fn)
        except Exception:
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    mods.add(a.name.split(".")[0])
            elif isinstance(n, ast.ImportFrom):
                if n.level == 0 and n.module:
                    mods.add(n.module.split(".")[0])

    third = sorted(m for m in mods if m and m not in std and m not in local)
    have, missing = [], []
    for m in third:
        pkg = PKG_MAP.get(m, m)
        if pkg == "":
            continue
        if m.lower() in inst or pkg.lower().replace("-", "_") in inst:
            have.append((m, pkg))
        else:
            missing.append((m, pkg))
    return files, have, missing
# ============================================================================


def run_pip_cmd(py_exe, args, use_mirror, done_cb=None):
    """在后台线程执行 pip 命令，日志回主线程写入，避免界面卡死。"""
    install_cmds = {"install"}
    if use_mirror and len(args) >= 2 and args[0] in install_cmds:
        args += ["-i", TSINGHUA_SOURCE]

    log_print(f">>> 使用解释器：{py_exe}")
    log_print(f">>> 命令: {' '.join(args)}")

    def worker():
        popen_kwargs = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen([py_exe] + args, **popen_kwargs)
            while True:
                line = proc.stdout.readline()
                if not line and proc.poll() is not None:
                    break
                if line:
                    root.after(0, lambda s=line.rstrip(): log_print(s))
            ret_code = proc.returncode
        except Exception as e:
            root.after(0, lambda: log_print(f"❌ 执行异常：{e}"))
            ret_code = -1
        root.after(0, lambda: log_print(f"<<<< 执行完成，返回码：{ret_code}\n"))
        if done_cb:
            root.after(0, done_cb)

    threading.Thread(target=worker, daemon=True).start()


# ====================== 系统环境 5个功能 ======================
def sys_install():
    pkg = entry_pkg.get().strip()
    if not pkg:
        log_print("⚠️ 请输入包名称！")
        return
    run_pip_cmd(sys.executable, ["-m", "pip", "install", pkg], var_mirror.get())

def sys_uninstall():
    pkg = entry_pkg.get().strip()
    if not pkg:
        log_print("⚠️ 请输入包名称！")
        return
    run_pip_cmd(sys.executable, ["-m", "pip", "uninstall", "-y", pkg], var_mirror.get())

def sys_upgrade_pkg():
    pkg = entry_pkg.get().strip()
    if not pkg:
        log_print("⚠️ 请输入包名称！")
        return
    run_pip_cmd(sys.executable, ["-m", "pip", "install", "--upgrade", pkg], var_mirror.get())

def sys_list():
    run_pip_cmd(sys.executable, ["-m", "pip", "list"], var_mirror.get())

def sys_upgrade_pip():
    run_pip_cmd(sys.executable, ["-m", "pip", "install", "--upgrade", "pip"], var_mirror.get())

# ====================== 虚拟环境 6个功能 ======================
def venv_install():
    pkg = entry_pkg.get().strip()
    venv_dir = entry_venv.get().strip()
    if not pkg:
        log_print("⚠️ 请输入包名称！")
        return
    py_venv = get_venv_python(venv_dir)
    if py_venv is None:
        log_print("❌ 虚拟环境目录无效，找不到python.exe！")
        return
    run_pip_cmd(py_venv, ["-m", "pip", "install", pkg], var_mirror.get())

def venv_uninstall():
    pkg = entry_pkg.get().strip()
    venv_dir = entry_venv.get().strip()
    if not pkg:
        log_print("⚠️ 请输入包名称！")
        return
    py_venv = get_venv_python(venv_dir)
    if py_venv is None:
        log_print("❌ 虚拟环境目录无效！")
        return
    run_pip_cmd(py_venv, ["-m", "pip", "uninstall", "-y", pkg], var_mirror.get())

def venv_upgrade_pkg():
    pkg = entry_pkg.get().strip()
    venv_dir = entry_venv.get().strip()
    if not pkg:
        log_print("⚠️ 请输入包名称！")
        return
    py_venv = get_venv_python(venv_dir)
    if py_venv is None:
        log_print("❌ 虚拟环境目录无效！")
        return
    run_pip_cmd(py_venv, ["-m", "pip", "install", "--upgrade", pkg], var_mirror.get())

def venv_list():
    venv_dir = entry_venv.get().strip()
    py_venv = get_venv_python(venv_dir)
    if py_venv is None:
        log_print("❌ 虚拟环境目录无效！")
        return
    run_pip_cmd(py_venv, ["-m", "pip", "list"], var_mirror.get())

def venv_upgrade_pip():
    venv_dir = entry_venv.get().strip()
    py_venv = get_venv_python(venv_dir)
    if py_venv is None:
        log_print("❌ 虚拟环境目录无效！")
        return
    run_pip_cmd(py_venv, ["-m", "pip", "install", "--upgrade", "pip"], var_mirror.get())

def venv_fix_pip():
    venv_dir = entry_venv.get().strip()
    py_venv = get_venv_python(venv_dir)
    if py_venv is None:
        log_print("❌ 虚拟环境目录无效！")
        return
    log_print("正在修复虚拟环境pip（ensurepip）...")
    run_pip_cmd(py_venv, ["-m", "ensurepip", "--upgrade"], var_mirror.get())

def browse_venv():
    folder = filedialog.askdirectory(title="选择虚拟环境存放的父文件夹")
    if folder:
        entry_venv.delete(0, tk.END)
        entry_venv.insert(0, folder)

def create_venv():
    base_path = entry_venv.get().strip()
    if not base_path:
        log_print("⚠️ 请先使用浏览选择父文件夹！")
        return
    if not os.path.isdir(base_path):
        log_print(f"❌ 父目录不存在：{base_path}")
        return
    env_name = simpledialog.askstring("新建虚拟环境", "请输入虚拟环境文件夹名称：", initialvalue="venv")
    if not env_name:
        log_print("ℹ️ 已取消创建")
        return
    venv_dir = os.path.join(base_path, env_name)
    if os.path.exists(venv_dir):
        log_print(f"❌ 目录 {venv_dir} 已经存在，不能重复创建！")
        return
    log_print(f">>> 开始创建虚拟环境：{venv_dir}")

    def worker():
        popen_kwargs = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "text": True}
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen([sys.executable, "-m", "venv", venv_dir], **popen_kwargs)
            while True:
                line = proc.stdout.readline()
                if not line and proc.poll() is not None:
                    break
                if line:
                    root.after(0, lambda s=line.rstrip(): log_print(s))
            ret_code = proc.returncode
        except Exception as e:
            root.after(0, lambda: log_print(f"❌ 创建异常：{e}"))
            ret_code = -1
        if ret_code == 0:
            root.after(0, lambda: log_print(
                f"✅ 虚拟环境创建成功！路径：{venv_dir}\n提示：部分python版本创建后缺少pip，可点【修复pip】"))
            root.after(0, lambda: (entry_venv.delete(0, tk.END), entry_venv.insert(0, venv_dir)))
        else:
            root.after(0, lambda: log_print(f"❌ 创建虚拟环境失败，返回码：{ret_code}\n"))

    threading.Thread(target=worker, daemon=True).start()

# ====================== 依赖检测 3个功能 ======================
def browse_scan_dir():
    folder = filedialog.askdirectory(title="选择要扫描依赖的目录")
    if folder:
        entry_scan.delete(0, tk.END)
        entry_scan.insert(0, folder)

def scan_deps():
    directory = entry_scan.get().strip()
    if not directory or not os.path.isdir(directory):
        log_print("⚠️ 目录无效，请先浏览选择有效目录！")
        return
    log_print(f">>> 正在扫描目录依赖：{directory}")

    def worker():
        try:
            files, have, missing = probe_directory(directory)
        except Exception as e:
            root.after(0, lambda: log_print(f"❌ 扫描异常：{e}"))
            return
        # 回主线程：缓存缺失列表 + 打印清单
        def ui_update():
            _last_missing.clear()
            _last_missing.extend(missing)
            log_print(f"扫描到 {len(files)} 个 .py 文件：")
            for fn in files:
                log_print("  - " + fn)
            log_print("")
            if not have and not missing:
                log_print("★ 未发现任何第三方库引用，全部为标准库 / 本地模块，无需 pip 安装。")
            else:
                if have:
                    log_print("已安装的第三方库（跳过）：")
                    for m, p in have:
                        log_print(f"   [有] {m}   (pip: {p})")
                    log_print("")
                if missing:
                    log_print("★ 检测到以下第三方库尚未安装：")
                    for m, p in missing:
                        log_print(f"   [缺] {m}   -->   pip install {p}")
                else:
                    log_print("★ 所用到的第三方库均已安装，无需操作。")
            log_print("")
            if missing:
                log_print("👉 点【是（安装缺失）】逐个安装，或点【否（不安装）】取消。\n")
            else:
                log_print("（无缺失，无需安装）\n")
        root.after(0, ui_update)

    threading.Thread(target=worker, daemon=True).start()

def install_missing_deps():
    if not _last_missing:
        log_print("ℹ️ 没有待安装的缺失库，请先点【扫描目录依赖】。")
        return
    # 去重保序
    seen, pkgs = set(), []
    for _, p in _last_missing:
        if p not in seen:
            seen.add(p)
            pkgs.append(p)
    log_print(f">>> 开始安装 {len(pkgs)} 个缺失库：{' '.join(pkgs)}")

    def done_cb():
        log_print("✅ 缺失库安装流程结束。\n")

    def worker_chain():
        for p in pkgs:
            run_pip_cmd(sys.executable, ["-m", "pip", "install", p], var_mirror.get())
        # 全部派发完后提示（各命令自身会打返回码）
        root.after(0, done_cb)

    threading.Thread(target=worker_chain, daemon=True).start()

def cancel_missing_deps():
    if not _last_missing:
        log_print("ℹ️ 当前没有待处理的扫描结果。")
        return
    n = len({p for _, p in _last_missing})
    _last_missing.clear()
    log_print(f"ℹ️ 已取消安装（共 {n} 个缺失库未安装），扫描结果保留在日志中，可手动 pip 安装。\n")

# ====================== UI布局 ======================
root = tk.Tk()
root.title("PIP管理工具｜系统 + 虚拟环境 + 依赖检测")
root.geometry("920x660")

var_mirror = tk.BooleanVar(value=True)

# 第1行：包名称输入 + 镜像复选框
frame1 = ttk.Frame(root)
frame1.pack(pady=6, padx=10, fill="x")
ttk.Label(frame1, text="包名称：").pack(side=tk.LEFT)
entry_pkg = ttk.Entry(frame1)
entry_pkg.pack(side=tk.LEFT, padx=6, fill="x", expand=True)
entry_pkg.insert(0, "numpy")
chk_mirror = ttk.Checkbutton(frame1, text="使用清华镜像源", variable=var_mirror)
chk_mirror.pack(side=tk.LEFT, padx=10)

# 第2行：系统环境按钮 5个
frame2 = ttk.Frame(root)
frame2.pack(pady=6, padx=10)
ttk.Label(frame2, text="系统环境：").grid(row=0, column=0)
ttk.Button(frame2, text="安装", command=sys_install).grid(row=0, column=1, padx=3)
ttk.Button(frame2, text="卸载", command=sys_uninstall).grid(row=0, column=2, padx=3)
ttk.Button(frame2, text="升级", command=sys_upgrade_pkg).grid(row=0, column=3, padx=3)
ttk.Button(frame2, text="列出所有包", command=sys_list).grid(row=0, column=4, padx=3)
ttk.Button(frame2, text="pip升级", command=sys_upgrade_pip).grid(row=0, column=5, padx=3)

# 第3行：虚拟环境目录 + 浏览 + 创建
frame3 = ttk.Frame(root)
frame3.pack(pady=6, padx=10, fill="x")
ttk.Label(frame3, text="虚拟环境目录：").pack(side=tk.LEFT)
entry_venv = ttk.Entry(frame3)
entry_venv.pack(side=tk.LEFT, padx=6, fill="x", expand=True)
ttk.Button(frame3, text="浏览", command=browse_venv).pack(side=tk.LEFT)
ttk.Button(frame3, text="创建", command=create_venv).pack(side=tk.LEFT, padx=4)

# 第4行：虚拟环境按钮 6个
frame4 = ttk.Frame(root)
frame4.pack(pady=6, padx=10)
ttk.Label(frame4, text="虚拟环境：").grid(row=0, column=0)
ttk.Button(frame4, text="安装", command=venv_install).grid(row=0, column=1, padx=3)
ttk.Button(frame4, text="卸载", command=venv_uninstall).grid(row=0, column=2, padx=3)
ttk.Button(frame4, text="升级", command=venv_upgrade_pkg).grid(row=0, column=3, padx=3)
ttk.Button(frame4, text="列出所有包", command=venv_list).grid(row=0, column=4, padx=3)
ttk.Button(frame4, text="pip升级", command=venv_upgrade_pip).grid(row=0, column=5, padx=3)
ttk.Button(frame4, text="修复pip", command=venv_fix_pip).grid(row=0, column=6, padx=3)

# 第5行：依赖检测并安装（探测器已内联，无需 dep_probe.py）
frame5 = ttk.LabelFrame(root, text="依赖检测并安装（扫描目录 .py，自动识别缺失的第三方库）")
frame5.pack(pady=6, padx=10, fill="x")
row5a = ttk.Frame(frame5)
row5a.pack(pady=4, padx=6, fill="x")
ttk.Label(row5a, text="扫描目录：").pack(side=tk.LEFT)
entry_scan = ttk.Entry(row5a)
entry_scan.pack(side=tk.LEFT, padx=6, fill="x", expand=True)
entry_scan.insert(0, os.path.dirname(os.path.abspath(__file__)))
ttk.Button(row5a, text="浏览", command=browse_scan_dir).pack(side=tk.LEFT)
ttk.Button(row5a, text="扫描目录依赖", command=scan_deps).pack(side=tk.LEFT, padx=4)
row5b = ttk.Frame(frame5)
row5b.pack(pady=4, padx=6)
ttk.Label(row5b, text="发现缺失库后：").pack(side=tk.LEFT)
ttk.Button(row5b, text="是（安装缺失）", command=install_missing_deps).pack(side=tk.LEFT, padx=4)
ttk.Button(row5b, text="否（不安装）", command=cancel_missing_deps).pack(side=tk.LEFT, padx=4)

# 日志
ttk.Label(root, text="运行日志：").pack(anchor="w", padx=10)
log_box = scrolledtext.ScrolledText(root, height=16)
log_box.pack(padx=10, pady=4, fill="both", expand=True)

# ========== 底部链接栏 ==========
frame_bottom = ttk.Frame(root)
frame_bottom.pack(pady=4, padx=10, fill="x")

link_home = ttk.Label(frame_bottom, text="视频演示", foreground="blue", cursor="hand2")
link_home.pack(side=tk.LEFT)
link_home.bind("<Button-1>", open_home)

link_help = ttk.Label(frame_bottom, text="使用说明", foreground="blue", cursor="hand2")
link_help.pack(side=tk.RIGHT)
link_help.bind("<Button-1>", open_help)
# =============================================================

root.mainloop()
