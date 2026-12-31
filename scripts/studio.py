"""Compare UI versions in a disposable demo, with no live profile scans."""
import os, sys, time, ctypes
from pathlib import Path
import tkinter as tk
from PIL import ImageGrab
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from skilldock.config import load_config
from skilldock.engine import Engine
from skilldock.sandbox import seed_sandbox, _make_skill
from skilldock.ui.app import SkillDockApp, enable_dpi_awareness
from skilldock import paths
from skilldock.domain.models import OperationRequest

sim = ROOT / "sandbox" / "Studio"
out = ROOT / "comparison"
out.mkdir(exist_ok=True)
version = sys.argv[1]
if not sim.exists():
    seed_sandbox(str(sim))
    cfg = load_config(sim_root=sim)
    for i, (name, desc) in enumerate([
        ("brief-writer", "将会议要点整理成项目简报"),
        ("chart-studio", "将数据绘制成可视化图表"),
        ("data-check", "检查数据集中的缺失值与重复记录"),
        ("doc-reader", "提取 PDF 文档的章节和重点"),
        ("frontend-design", "设计网页布局与交互组件"),
        ("image-workshop", "批量生成商品图片与预览图"),
        ("meeting-notes", "根据会议纪要提取负责人和截止时间"),
        ("report-kit", "整理月度经营分析报告"),
        ("sheet-audit", "检查工作表的公式与对账差异"),
        ("site-check", "自动化检查网页加载和交互状态"),
        ("ui-review", "检查界面设计的层级与可读性"),
        ("weekly-report", "从项目记录生成周报"),
    ]):
        path = os.path.join(cfg.public_library.path, name)
        _make_skill(path,name,desc,"准备输入文件，说明希望检查的范围，再核对输出结果。")
        if i % 3 != 1:
            paths.create_junction(os.path.join(cfg.agent("workbuddy").skill_dir,name), path)
        if i % 4 == 0:
            paths.create_junction(os.path.join(cfg.agent("antigravity").skill_dir,name), path)
    with open(cfg.guide_path,"a",encoding="utf8") as f:
        f.write("| `data-check` | 两端 | 检查数据集中的缺失值与重复记录 | 检查这份订单表，按订单号找出重复记录，并汇总每列的缺失比例。 |\n")
cfg=load_config(sim_root=sim)
enable_dpi_awareness()
root=tk.Tk()
app=SkillDockApp(root,Engine(cfg),theme="dark")
def settle():
    root.update()
    time.sleep(.22)
    root.update()
def shot(win,name):
    settle()
    img=ImageGrab.grab(window=ctypes.windll.user32.GetAncestor(win.winfo_id(),2))
    assert img.getbbox()
    img.save(out/f"{version}-{name}.png")
def select(name):
    iid=next(i for i,r in app._row_by_iid.items() if r.name==name)
    app.table.selection_set(iid)
    app.table.focus(iid)
    app.table.see(iid)
    app._on_table_select()
    settle()
root.geometry("1500x880+10+10")
settle()
app._init_sashes()
select("data-check")
shot(root,"dark")
if version == "after":
    app.tabs[1].invoke()
    shot(root,"source")
    app.tabs[0].invoke()
    app.set_search("data-check")
    settle()
    assert len(app.table.get_children()) == 1
    app.search_entry.focus_force()
    settle()
    app.search_entry.event_generate("<Return>")
    settle()
    assert app.table.focus_get() == app.table
    assert app._selected_row.name == "data-check"
    app.set_search("")
    select("data-check")
dlg=app._edit_tags()
dlg.toggle("常用")
shot(dlg,"tags")
dlg.close()
plan=app.engine.plan(OperationRequest("bind",package_id=app._selected_row.package_id,agent_id="antigravity"))
dlg=app.open_plan_dialog(plan)
shot(dlg,"plan")
dlg.close()
app.apply_theme_mode("light",persist=False)
settle()
select("data-check")
shot(root,"light")
app.apply_theme_mode("dark",persist=False)
root.geometry("1200x720+10+10")
settle()
app._init_sashes()
app.select_scope("agent:workbuddy")
app.nav.selection_set("agent:workbuddy")
select("broken-demo")
shot(root,"compact")
root.destroy()
