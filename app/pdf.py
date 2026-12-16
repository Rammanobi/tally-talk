"""The last answer as a PDF."""
import io
from datetime import datetime
from xml.sax.saxutils import escape

from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


def make_pdf(question, answer):
    out, style = io.BytesIO(), getSampleStyleSheet()
    story = [Paragraph("Namma Oota Kitchens", style["Title"]), Paragraph(escape(question), style["Heading2"])]
    story += [Paragraph(escape(line), style["BodyText"]) if line else Spacer(1, 8) for line in answer.split("\n")]
    story += [Spacer(1, 12), Paragraph(f"Made {datetime.now():%d %b %Y %H:%M}. Dummy data.", style["Italic"])]
    SimpleDocTemplate(out, title=question[:80]).build(story)
    return out.getvalue()
