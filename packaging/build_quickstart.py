"""Regenerate the two portable PDFs with Pillow, ReportLab and a Chinese TrueType font."""
import argparse
from io import BytesIO
from pathlib import Path

from PIL import Image
from reportlab import rl_config
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph


HERE = Path(__file__).resolve().parent
REPO = "https://github.com/soundsec/Film-Foundry"
GUIDES = {
    "zh": {
        "title": "第一张胶片扫描",
        "intro": "把 Windows 基础包完整解压到一个新文件夹，双击 FilmFoundry.exe 打开图库。",
        "caption": "大图右上角点「追加照片…」，回图库勾选后点「追加到当前工作」。点「工作照片」查看全部照片，双击缩略图切换大图。",
        "steps": [
            ("选一张照片", "把照片拖入图库，选中缩略图，点「选材料，创建工作…」。想先用样图试一遍，可以在图库点「开始导览」。"),
            ("用自己的照片挑胶片", "选择一款彩色负片，把预览从色卡切到首张来源照片，再点「以此材料创建工作」。第一次可以沿用推荐的冲洗和扫描设置。"),
            ("保存第一张扫描", "将「观察与扫描」设为终点，预览满意后点击右下角的执行按钮，确认输出目录。默认结果保存在程序旁的 outputs 文件夹中。"),
        ],
        "tip": "想再调一次扫描？在图库打开已冲洗的底片，可从同一份底片另存扫描。",
        "help": "F1  查看本页指南",
        "link": "完整桌面指南（在线）",
        "url": REPO + "/blob/main/docs/DESKTOP_GUIDE.md",
    },
    "en": {
        "title": "Your first film scan",
        "intro": "Extract the Windows base ZIP into a new folder. Double-click FilmFoundry.exe to open the library.",
        "caption": "Click Add photos… above the preview, select library photos, then click Add to current work.",
        "steps": [
            ("Pick a photo", "Drag a photo into the library, select its thumbnail and click Choose material… to continue. To try a sample first, click Start tour in the library."),
            ("Choose a film stock", "Pick a color negative and switch the preview from the color chart to your first source photo. Click Create work with this material. Keep the suggested bath and scanner for your first run."),
            ("Save the scan", "Set Observe &amp; scan as the endpoint. When the preview looks right, click the action button at the lower right and confirm the output folder. By default, results go in outputs beside the app."),
        ],
        "tip": "Want a different scan? Open the developed negative in the library and save a new scan from it.",
        "help": "F1  Open the page guide",
        "link": "Full desktop guide (online)",
        "url": REPO + "/blob/main/docs/DESKTOP_GUIDE.en.md",
    },
}


def write_guide(lang, data, output):
    width, height = A4
    left = 42
    measure = width - 2 * left
    regular, heading = ("Chinese", "Chinese") if lang == "zh" else ("Helvetica", "Helvetica-Bold")
    ink, muted, accent = (HexColor(s) for s in ("#192421", "#41544D", "#735323"))
    pdf = canvas.Canvas(str(output), pagesize=A4, pageCompression=1, invariant=1, lang="zh-CN" if lang == "zh" else "en")
    pdf.setTitle("Film Foundry | " + data["title"])
    pdf.setAuthor("Film Foundry")

    def label(x, top, value, font, size, color=ink):
        pdf.setFillColor(color)
        pdf.setFont(font, size)
        pdf.drawString(x, height - top, value)

    def paragraph(top, x, space, value, size, leading):
        style = ParagraphStyle("body", fontName=regular, fontSize=size, leading=leading,
                               textColor=ink, wordWrap="CJK" if lang == "zh" else None)
        body = Paragraph(value, style)
        _, used = body.wrap(space, height)
        body.drawOn(pdf, x, height - top - used)
        return top + used

    label(left, 41, "FILM FOUNDRY", "Helvetica-Bold", 12)
    pdf.setFont("Helvetica", 10)
    pdf.setFillColor(muted)
    pdf.drawRightString(width - left, height - 41, "Windows  /  0.5.1")
    pdf.setStrokeColor(HexColor("#BBAC8F"))
    pdf.line(left, height - 52, width - left, height - 52)
    label(left, 96, data["title"], heading, 33)
    paragraph(110, left, measure, data["intro"], 12, 16)

    source = HERE.parent / "docs" / "images" / "desktop-0.5.1" / f"workbench.{lang}.png"
    with Image.open(source) as image:
        jpeg = BytesIO()
        image.convert("RGB").save(jpeg, "JPEG", quality=82, subsampling=0, optimize=True)
        image_height = measure * image.height / image.width
    jpeg.seek(0)
    pdf.drawImage(ImageReader(jpeg), left, height - 155 - image_height, measure, image_height)
    label(left, 155 + image_height + 16, data["caption"], regular, 9, muted)

    top = 499
    for index, (title, instructions) in enumerate(data["steps"], start=1):
        label(left, top + 2, str(index).zfill(2), "Helvetica-Bold", 12, accent)
        label(left + 34, top + 2, title, heading, 16)
        top = paragraph(top + 9, left + 34, measure - 34, instructions, 11, 15) + 25
    tip_bottom = paragraph(top - 5, left + 34, measure - 34, data["tip"], 10, 14)
    if tip_bottom > height - 73:
        raise ValueError(f"{lang} text exceeds the page")
    pdf.line(left, 54, width - left, 54)
    label(left, height - 34, data["help"], regular, 10, muted)
    label_width = pdfmetrics.stringWidth(data["link"], regular, 10)
    link_x = width - left - label_width
    label(link_x, height - 34, data["link"], regular, 10, accent)
    pdf.linkURL(data["url"], (link_x - 2, 30, width - left + 2, 47))
    pdf.showPage()
    pdf.save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cjk-font", type=Path, required=True, help="Static Chinese TrueType font to subset and embed")
    args = parser.parse_args()
    rl_config.useA85 = False
    pdfmetrics.registerFont(TTFont("Chinese", str(args.cjk_font)))
    for lang, guide in GUIDES.items():
        write_guide(lang, guide, HERE / f"Quickstart.{lang}.pdf")
