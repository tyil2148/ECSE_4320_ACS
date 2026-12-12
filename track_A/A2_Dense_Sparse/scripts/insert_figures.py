#!/usr/bin/env python3
"""Insert generated PNGs at the six figure slots in the editable report."""
import argparse
from pathlib import Path
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('run',type=Path)
p.add_argument('--template',type=Path,default=Path(__file__).resolve().parents[1]/'report/A2_Report.docx')
p.add_argument('--out',required=True,type=Path)
args=p.parse_args()
doc=Document(args.template)
slots=[p for p in doc.paragraphs if p.text.startswith('[Insert ') and p.text.endswith('.png]')]
if len(slots)!=6:
    p.error('Expected six [Insert filename.png] paragraphs in the report.')
for slot in slots:
    img=args.run/'figures'/slot.text[len('[Insert '):-1]
    slot.clear()
    slot.alignment=WD_ALIGN_PARAGRAPH.CENTER
    slot.add_run().add_picture(str(img),width=Inches(5.8))
with args.out.open('xb') as dest:
    doc.save(dest)
print(args.out)
