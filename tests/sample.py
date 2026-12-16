"""Synthetic one-page fixture. No personal or published documents."""
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from pathlib import Path
out=Path(__file__).resolve().parents[1]/'output'
out.mkdir(exist_ok=True)
for name,file in [('T','times'),('B','timesbd'),('I','timesi')]:
    pdfmetrics.registerFont(TTFont(name,'C:/Windows/Fonts/'+file+'.ttf'))
pdf=Canvas(str(out/'Annealing and yield strength.pdf'),pagesize=(510,680))
pdf.setTitle('Annealing and yield strength')
def txt(x,y,s,font='T',size=12,col='#183444'):
    pdf.setFillColor(HexColor(col))
    pdf.setFont(font,size)
    pdf.drawString(x,y,s)
def rule(x1,y1,x2,y2,col='#BDCBCD',width=.7):
    pdf.setStrokeColor(HexColor(col))
    pdf.setLineWidth(width)
    pdf.line(x1,y1,x2,y2)
def paragraph(y,s):
    row=''
    for word in s.split():
        if pdfmetrics.stringWidth((row+' '+word).strip(),'T',13)>412:
            txt(48,y,row,'T',13)
            y-=18
            row=''
        row=(row+' '+word).strip()
    if row:txt(48,y,row,'T',13)
txt(48,641,'MATERIALS SCIENCE     /     SIMULATED DATA','B',9,'#11736A')
txt(442,641,'01','B',10)
rule(48,629,462,629,'#13756E',1.4)
txt(48,584,'Annealing and yield strength','B',26)
txt(48,538,'Abstract','B',17)
paragraph(511,'This example illustrates how heat treatment can change the mechanical properties of an alloy. The yield strength increased from 350 MPa to 580 MPa after annealing. All data are synthetic.')
txt(48,420,'Results','B',17)
paragraph(395,'The increase in yield strength may be associated with precipitation strengthening. Measurements of grain size would help distinguish this mechanism from grain boundary strengthening.')
for n in range(4):
    y=117+n*40
    rule(111,y,412,y)
    txt(80,y-3,str(n*200),'T',11)
txt(76,255,'MPa','B',11)
for x,v,c in [(157,350,'#6B8697'),(298,580,'#13756E')]:
    pdf.setFillColor(HexColor(c))
    pdf.rect(x,117,65,v*.2,fill=1,stroke=0)
    txt(x+23,124+v*.2,str(v),'B',12)
    txt(x+29,98,'A' if v==350 else 'B','B',11)
rule(111,117,412,117,'#183444')
txt(48,56,'Figure 1. Yield strength before (A) and after (B) annealing.','T',12)
pdf.showPage()
pdf.save()
