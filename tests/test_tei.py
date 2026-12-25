"""The TEI reader, on an invented article."""

import pytest

from commatlas import tei

XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
 <teiHeader><fileDesc>
  <titleStmt><title level="a" type="main">Sharing invented news</title></titleStmt>
  <publicationStmt><availability><licence target="https://creativecommons.org/licenses/by/4.0/">
   <p>Open access</p></licence></availability></publicationStmt>
  <sourceDesc><biblStruct><analytic><author><persName>Nobody</persName></author></analytic>
  </biblStruct></sourceDesc></fileDesc>
  <profileDesc><abstract><div><p>We coded invented posts.</p></div></abstract></profileDesc>
 </teiHeader>
 <text>
  <body>
   <div><head n="1">Introduction</head>
    <p><s>First sentence <ref type="bibr">(Nobody, 2020)</ref>.</s><s>Second sentence.</s></p>
    <div><head>Nested part</head><p>Inside the nested part.</p></div>
   </div>
   <div><head n="2">Method</head><p>Two coders <hi>agreed</hi> well.
     <note place="foot" n="3">A note inside a paragraph.</note> The paragraph goes on.</p>
     <list><item>one item</item><item>another item</item></list><formula>a = 1</formula></div>
   <figure type="table"><head>Table 1</head><label>1</label><figDesc>Agreement by variable</figDesc>
    <table><row><cell>Variable</cell><cell>Alpha</cell></row>
     <row><cell>Tone</cell><cell>.81</cell></row></table><note>Alpha is invented.</note></figure>
   <figure><head>Figure 1</head><figDesc>A curve.</figDesc></figure>
   <note place="foot" n="1">The first note.</note>
  </body>
  <back>
   <div type="acknowledgement"><div><head>Thanks</head><p>To nobody.</p></div></div>
   <div type="availability"><div><p>The data are in an invented archive.</p></div></div>
   <div type="annex"><div><head>Appendix A</head><p>The codebook.</p></div></div>
   <div type="references"><listBibl><biblStruct><analytic><title>A reference left out</title>
   </analytic></biblStruct></listBibl></div>
  </back>
 </text>
</TEI>"""


def test_every_part_is_read_and_the_references_are_left_out():
    d = tei.parse(XML)
    assert d.title == "Sharing invented news" and d.abstract == ("We coded invented posts.",)
    assert [s.heading for s in d.body] == ["1 Introduction", "Nested part", "2 Method"]
    assert d.body[0].paragraphs == ("First sentence (Nobody, 2020). Second sentence.",)
    assert d.body[1].paragraphs == ("Inside the nested part.",)
    assert d.body[2].paragraphs == (
        "Two coders agreed well. The paragraph goes on.",
        "one item another item",
        "a = 1",
    )
    assert d.notes == ["[3] A note inside a paragraph.", "[1] The first note."]
    assert d.tables == [
        tei.Table(
            "Table 1 Agreement by variable Alpha is invented.",
            (("Variable", "Alpha"), ("Tone", ".81")),
        )
    ]
    assert d.captions == ["Figure 1 A curve."]
    assert [(s.kind, tei.section_name(s)) for s in d.back] == [
        ("acknowledgement", "Thanks"),
        ("availability", "Data availability"),
        ("annex", "Appendix A"),
    ]
    assert any("by/4.0" in x for x in d.licences)
    text = tei.full_text("The work's own title", d)
    assert text.startswith("Title: The work's own title\n")
    assert "Tone | .81" in text and "## Data availability\nThe data are in" in text
    assert "A reference left out" not in text and "Nobody" not in text.replace("(Nobody", "")
    assert text.index("ABSTRACT") < text.index("BODY") < text.index("NOTES") < text.index("TABLES")


def test_no_word_of_the_text_is_lost():
    words, lost = tei.lost_words(XML, tei.parse(XML))
    assert words > 60 and lost == 0
    doc = tei.parse(XML)
    doc.notes.clear()
    assert tei.lost_words(XML, doc)[1] >= 5  # the measure sees a part that is not kept


def test_the_opening_and_the_statements():
    d = tei.parse(XML)
    assert "1 Introduction" in d.opening() and "Two coders agreed" in d.body_text()
    assert "The first note." not in d.body_text()
    said = list(d.statements())
    assert "[1] The first note." in said and "The data are in an invented archive." in said


@pytest.mark.parametrize("bad", [b"", b"<TEI", b"<html/>", b"%PDF-1.5"])
def test_a_file_that_is_not_tei_is_refused_without_its_text(bad):
    with pytest.raises(tei.TeiError) as error:
        tei.parse(bad)
    assert "PDF" not in str(error.value)


def test_an_empty_text_gives_an_empty_document():
    d = tei.parse(b'<TEI xmlns="http://www.tei-c.org/ns/1.0"><teiHeader/><text/></TEI>')
    assert d.title == "" and d.body_text() == "" and d.headings() == []
