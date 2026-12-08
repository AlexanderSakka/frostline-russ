# Makes ticket-head.jpg (beside this file): the FROSTLINES JULEFEST title from assets/julefest-title.png
# on the ticket's card colour, for the top of the PDF ticket the Lambda attaches to the confirmation
# e-mail. Run it after changing the title, then ./deploy.sh (the JPEG ships in the Lambda's zip):
#   python3.14 _source/pulebord/render-ticket-head.py
import pathlib
from PIL import Image

HERE = pathlib.Path(__file__).resolve().parent
CARD = (20, 20, 24)   # #141418, the CARD colour in ticket.py; the JPEG's background must match it
WIDTH = 1008          # px; the PDF shows it 252 pt wide, so 4 px per point

title = Image.open(HERE.parent.parent / "assets" / "julefest-title.png").convert("RGBA")
flat = Image.new("RGBA", title.size, CARD + (255,))
flat.alpha_composite(title)
img = flat.convert("RGB").resize((WIDTH, round(title.height * WIDTH / title.width)), Image.LANCZOS)
# baseline (not progressive) JPEG without chroma subsampling: PDF readers all take it, and the flat
# background stays the card colour exactly
img.save(HERE / "ticket-head.jpg", quality=90, subsampling=0, optimize=True, progressive=False)
print("ticket-head.jpg", img.size, (HERE / "ticket-head.jpg").stat().st_size // 1024, "KB")
