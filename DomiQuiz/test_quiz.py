"""Headless tests for Domi Quiz. They never open a Tk window."""

import ast
import copy
import random
import re
import shutil
import sys
import tempfile
import traceback
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import domi_quiz  # noqa: E402


EXPECTED_TOPICS = [
    ("Unit 1", "Levels of organization", 1, 8),
    ("Unit 1", "Metric system", 2, 8),
    ("Unit 1", "Dimensional analysis", 1, 8),
    ("Unit 1", "Atoms", 6, 15),
    ("Unit 1", "Bonds", 1, 8),
    ("Unit 1", "Periodic chart", 1, 8),
    ("Unit 1", "Organ systems", 1, 8),
    ("Unit 2", "Properties of water", 2, 8),
    ("Unit 2", "pH", 2, 8),
    ("Unit 2", "Dehydration synthesis and hydrolysis", 1, 8),
    ("Unit 2", "Carbohydrates", 1, 8),
    ("Unit 2", "Lipids", 2, 8),
    ("Unit 2", "Proteins", 1, 8),
    ("Unit 2", "Nucleic acids", 2, 8),
    ("Unit 3", "Cell transport", 2, 8),
    ("Unit 3", "Cell organelles", 2, 8),
    ("Unit 3", "Cell/plasma membrane", 2, 8),
    ("Unit 3", "DNA transcription", 3, 15),
    ("Unit 3", "DNA/RNA translation", 3, 15),
    ("Unit 4", "Homeostasis and feedback", 1, 8),
    ("Unit 4", "Mitosis", 2, 8),
    ("Unit 4", "Meiosis", 2, 8),
    ("Unit 4", "Cellular respiration", 4, 15),
    ("Unit 4", "Energy and enzymes", 1, 8),
]

CANONICAL = {
    "Which level of organization is the first one that shows the characteristics of life?": "the cell",
    "The prefix kilo- means": "1000",
    "The prefix centi- means": "1/100",
    "The prefix milli- means": "1/1000",
    "An atom loses one electron and nothing else changes. What is its charge?": "+1",
    "An ion with a charge of +1, formed by losing one electron, is called a": "cation",
    "An atom gains one electron and nothing else changes. What is its charge?": "-1",
    "An ion with a charge of -1, formed by gaining one electron, is called an": "anion",
    "Isotopes of an element have": "same number of protons but different numbers of neutrons",
    "How many valence electrons does a neutral carbon atom have?": "4",
    "How many valence electrons does a neutral oxygen atom have?": "6",
    "How many neutrons are in carbon-14?": "8",
    "Which lipid does not contain fatty acids?": "steroid",
    "Which polysaccharide is the energy-storage form in animals, including liver and muscle?": "glycogen",
    "Which polysaccharide makes up plant cell walls?": "cellulose",
    "Which polysaccharide is found in fungal cell walls and arthropod exoskeletons?": "chitin",
    "During which stage of transcription does RNA polymerase attach to the promoter?": "initiation",
    "Which sequences are cut out of the pre-mRNA?": "introns",
    "The large and small ribosomal subunits join during which stage of translation?": "initiation",
    "Where does translation occur?": "ribosome in the cytoplasm or on the rough ER",
    "The function of tRNA is to": "amino acid",
    "Gametes produced by meiosis are": "haploid",
    "DNA is replicated during which part of the cell cycle?": "S phase",
    "Ubiquinone (CoQ) delivers electrons to": "Complex III",
    "Protons pumped by the electron transport chain accumulate in the": "intermembrane space",
    "Which statement about enzymes is NOT true?": "used up",
    "Fill in the blank: Sweating when body temperature rises is _____ feedback.": "negative",
    "During labor, oxytocin causes contractions, and those contractions cause more oxytocin release. This is": "positive feedback",
}


def sentence_count(text: str) -> int:
    masked = re.sub(r"\d+\.\d+", lambda match: match.group(0).replace(".", ""), text)
    parts = re.split(r"[.!?]+", masked.strip())
    return len([part for part in parts if part.strip()])


def bank():
    questions = domi_quiz.load_question_bank()
    assert questions, "question bank failed to load"
    return questions


def test_import_does_not_touch_tkinter():
    source = Path(domi_quiz.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        assert not any(name and "tkinter" in name for name in names)
    assert callable(domi_quiz.main)


def test_bank_matches_exam_topics_and_minimums():
    questions = bank()
    counts = Counter((item["unit"], item["topic"]) for item in questions)
    seen = set(counts)
    expected = {(unit, topic) for unit, topic, _weight, _minimum in EXPECTED_TOPICS}
    assert seen == expected
    for unit, topic, weight, minimum in EXPECTED_TOPICS:
        assert domi_quiz.EXAM_WEIGHTS[(unit, topic)] == weight
        assert counts[(unit, topic)] >= minimum
        assert counts[(unit, topic)] >= weight * 8
    stems = [item["question"] for item in questions]
    assert len(stems) == len(set(stems))
    for item in questions:
        assert domi_quiz.validate_question(item)
        assert item["source"] == "bank"
        assert 1 <= sentence_count(item["explanation"]) <= 3
        correct = item["options"][item["correct_index"]]
        assert correct.strip()


def test_canonical_facts():
    by_stem = {item["question"]: item for item in bank()}
    for stem, snippet in CANONICAL.items():
        assert stem in by_stem, stem
        answer = by_stem[stem]["options"][by_stem[stem]["correct_index"]]
        assert snippet.lower() in answer.lower(), f"{stem} -> {answer}"


def test_shuffle_keeps_the_correct_answer_and_does_not_mutate():
    original = bank()[0]
    snapshot = copy.deepcopy(original["options"])
    orders = set()
    correct = original["options"][original["correct_index"]]
    for seed in range(40):
        shuffled = domi_quiz.shuffle_answers(original, random.Random(seed))
        assert shuffled["options"][shuffled["correct_index"]] == correct
        orders.add(tuple(shuffled["options"]))
    assert original["options"] == snapshot
    assert len(orders) > 1


def test_picker_never_runs_out_and_waits_to_repeat():
    questions = bank()
    picker = domi_quiz.QuestionPicker(questions, [], random.Random(12345))
    total = len(questions)
    first = [picker.next_question()["id"] for _ in range(total)]
    assert len(set(first)) == total
    second = [picker.next_question()["id"] for _ in range(total)]
    assert len(set(second)) == total
    for _ in range(1000):
        question = picker.next_question()
        assert question is not None
        assert question["options"][question["correct_index"]]
        assert domi_quiz.validate_question(question)


def test_picker_respects_topic_and_unit_filters():
    questions = bank()
    for unit, topic, _weight, _minimum in EXPECTED_TOPICS:
        picker = domi_quiz.QuestionPicker(questions, [], random.Random(1))
        picker.set_filter(topic)
        count = sum(1 for item in questions if item["topic"] == topic)
        drawn = [picker.next_question() for _ in range(count)]
        assert len({item["id"] for item in drawn}) == count
        assert all(item["topic"] == topic and item["unit"] == unit for item in drawn)
    picker = domi_quiz.QuestionPicker(questions, [], random.Random(2))
    picker.set_filter("Unit 3")
    for _ in range(200):
        question = picker.next_question()
        assert question["unit"] == "Unit 3"
    empty = domi_quiz.QuestionPicker([], [])
    assert empty.next_question() is None


def test_exam_weight_shows_up_in_a_long_run():
    picker = domi_quiz.QuestionPicker(bank(), [], random.Random(7))
    counts = Counter()
    for _ in range(4000):
        counts[picker.next_question()["topic"]] += 1
    assert counts["Atoms"] > counts["Cellular respiration"]
    assert counts["Cellular respiration"] > counts["DNA transcription"]
    assert counts["DNA transcription"] > counts["Metric system"]
    assert counts["Metric system"] > counts["Bonds"]


def test_slide_mix_is_about_80_20_when_both_exist():
    picker = domi_quiz.QuestionPicker([], [], random.Random(0))
    group = [
        {"source": "bank", "id": "b"},
        {"source": "slide", "id": "s"},
    ]
    counts = Counter()
    for _ in range(2000):
        counts[picker._choose_source(group)["source"]] += 1
    fraction = counts["slide"] / 2000
    assert domi_quiz.BANK_DRAW_PROBABILITY == 0.80
    assert 0.15 < fraction < 0.25
    assert 0.75 < counts["bank"] / 2000 < 0.85


def test_filtered_pool_uses_every_slide_question_before_repeating():
    base = [item for item in bank() if item["topic"] == "Bonds"]
    slides = []
    for index in range(4):
        slides.append({
            "id": f"slide-test-{index}",
            "source": "slide",
            "unit": "Unit 1",
            "topic": "Bonds",
            "question": f"Slide bond question {index}",
            "options": ["ionic", "covalent", "hydrogen", "metallic"],
            "correct_index": 0,
            "explanation": "Because the picture shows ions.",
        })
    picker = domi_quiz.QuestionPicker(base, slides, random.Random(3))
    picker.set_filter("Bonds")
    drawn = [picker.next_question() for _ in range(len(base) + len(slides))]
    assert len({item["id"] for item in drawn}) == len(base) + len(slides)
    assert sum(item["source"] == "slide" for item in drawn) == 4
    for _ in range(1000):
        assert picker.next_question()["topic"] == "Bonds"


def _sample_pptx(folder: Path) -> Path:
    from pptx import Presentation
    from pptx.util import Inches

    path = folder / "lecture_sample.pptx"
    presentation = Presentation()
    layout = presentation.slide_layouts[1]

    water = presentation.slides.add_slide(layout)
    water.shapes.title.text = "Properties of Water"
    frame = water.placeholders[1].text_frame
    frame.text = "Cohesion: water molecules stick to each other"
    for line in (
        "Adhesion: water molecules stick to other surfaces",
        "Hydrophilic: a substance that dissolves in or mixes with water",
        "Hydrophobic: a substance that does not mix with water",
    ):
        frame.add_paragraph().text = line

    enzymes = presentation.slides.add_slide(layout)
    enzymes.shapes.title.text = "Energy and Enzymes"
    frame = enzymes.placeholders[1].text_frame
    frame.text = "Enzyme: a biological catalyst that speeds up a reaction"
    for line in (
        "Activation energy: the energy barrier that must be overcome for a reaction to start",
        "Active site: the pocket on an enzyme where the substrate binds",
        "Denature: a change in an enzyme shape that makes it stop working",
    ):
        frame.add_paragraph().text = line

    junk = presentation.slides.add_slide(layout)
    junk.shapes.title.text = "Click to add title"
    frame = junk.placeholders[1].text_frame
    frame.text = "Click to add text"
    frame.add_paragraph().text = "4"
    frame.add_paragraph().text = "Slide 3"

    logistics = presentation.slides.add_slide(layout)
    logistics.shapes.title.text = "Friday logistics"
    frame = logistics.placeholders[1].text_frame
    frame.text = "Office hours are Friday at noon in the tutoring lab"
    frame.add_paragraph().text = "Bring a notebook and a pencil"

    carbs = presentation.slides.add_slide(layout)
    carbs.shapes.title.text = "Carbohydrates"
    table = carbs.shapes.add_table(2, 2, Inches(0.5), Inches(2.0), Inches(8), Inches(1.4)).table
    table.cell(0, 0).text = "Glycogen"
    table.cell(0, 1).text = "the energy-storage polysaccharide in animals"
    table.cell(1, 0).text = "Chitin"
    table.cell(1, 1).text = "the polysaccharide in fungal cell walls and arthropod exoskeletons"

    nucleic = presentation.slides.add_slide(layout)
    nucleic.shapes.title.text = "Nucleic acids"
    nucleic.placeholders[1].text_frame.text = "Deoxyribose: the sugar found in DNA"
    nucleic.notes_slide.notes_text_frame.text = "Ribose: the sugar found in RNA"

    presentation.save(str(path))
    return path


def test_slide_questions_come_from_real_pptx_content():
    folder = Path(tempfile.mkdtemp(prefix="domiquiz-"))
    try:
        path = _sample_pptx(folder)
        questions = domi_quiz.questions_from_pptx(path)
        assert len(questions) >= 8
        document = domi_quiz.extract_pptx(path)
        chunks = []
        for slide in document["slides"]:
            chunks.append(slide["title"])
            chunks.extend(slide["fragments"])
        blob = "\n".join(chunks).lower()
        topics = set()
        saw_ribose = False
        saw_glycogen = False
        for question in questions:
            assert domi_quiz.validate_question(question)
            assert question["source"] == "slide"
            topics.add((question["unit"], question["topic"]))
            assert question["slide_file"] == "lecture_sample.pptx"
            assert f"slide {question['slide_number']}" in question["explanation"]
            assert question["slide_text"] in question["explanation"]
            assert "click to add" not in question["question"].lower()
            assert "office hours" not in question["slide_text"].lower()
            for option in question["options"]:
                assert option.lower() in blob
            if "ribose" in question["slide_text"].lower():
                saw_ribose = True
                assert question["topic"] == "Nucleic acids"
            if "glycogen" in question["slide_text"].lower() or "chitin" in question["slide_text"].lower():
                saw_glycogen = True
                assert question["topic"] == "Carbohydrates"
        assert ("Unit 2", "Properties of water") in topics
        assert ("Unit 4", "Energy and enzymes") in topics
        assert saw_ribose, "notes were not turned into a question"
        assert saw_glycogen, "table cells were not turned into a question"
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_bad_files_are_skipped_and_duplicates_are_read_once():
    folder = Path(tempfile.mkdtemp(prefix="domiquiz-bad-"))
    try:
        good = _sample_pptx(folder)
        shutil.copy(good, folder / "copy_of_lecture.pptx")
        (folder / "bad.pptx").write_text("this is not a powerpoint file", encoding="utf-8")
        (folder / "old.ppt").write_bytes(b"\xd0\xcf\x11\xe0not a real presentation")
        assert domi_quiz.questions_from_pptx(folder / "bad.pptx") == []
        scan = domi_quiz.scan_slides([folder])
        assert scan.files_read == 1
        assert len(scan.questions) >= 8
        skipped = " ".join(scan.skipped).lower()
        assert "bad.pptx" in skipped
        assert "old.ppt" in skipped
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_slide_filters_drop_truncated_and_narrative():
    long_title = "Citric Acid Cycle ... Requires 2 cycles to fully metabolize one glucose molecule"
    bike = (
        "When you ride a bike to class you burn fuel and that is a long story about how bicycles "
        "work and how the chain moves and how the wheels turn and why you should wear a helmet "
        "every single day before lecture starts."
    )
    truncated = "Pyruvic acid loses 1 molecule of"
    assert len(bike) > 140
    assert len(long_title) > 60
    assert domi_quiz.ends_mid_phrase(truncated)
    assert not domi_quiz.is_quality_slide_text(truncated)
    assert not domi_quiz.is_quality_slide_text(bike)
    assert not domi_quiz.acceptable_option(truncated)
    document = {
        "file_name": "cycle.pptx",
        "slides": [
            {
                "number": 3,
                "title": long_title,
                "fragments": [
                    truncated,
                    "The citric acid cycle produces NADH and carbon dioxide in the matrix.",
                    bike,
                ],
            },
            {
                "number": 4,
                "title": "Glycolysis",
                "fragments": [
                    "Glycolysis: glucose is split into two pyruvate molecules in the cytoplasm",
                ],
            },
            {
                "number": 5,
                "title": "Enzymes",
                "fragments": [
                    "Enzyme: a protein that lowers activation energy for one reaction",
                ],
            },
            {
                "number": 6,
                "title": "DNA transcription",
                "fragments": [
                    "Transcription: RNA polymerase binds the promoter and builds RNA",
                ],
            },
            {
                "number": 7,
                "title": "Properties of Water",
                "fragments": [
                    "Cohesion: water molecules stick to other water molecules",
                ],
            },
        ],
    }
    questions = domi_quiz.generate_slide_questions([document])
    assert questions, "quality slides should still produce questions"
    blob = " ".join(
        question["question"] + " " + " ".join(question["options"]) + " " + question.get("slide_text", "")
        for question in questions
    ).lower()
    assert "pyruvic acid loses 1 molecule of" not in blob
    assert "bike" not in blob
    assert "requires 2 cycles" not in blob
    for question in questions:
        assert domi_quiz.validate_question(question)
        if question["question"].lower().startswith("which of the following belongs"):
            title = question["question"].split('"', 2)[1]
            assert len(title) <= 60
        for option in question["options"]:
            assert len(option) <= 140
            assert not domi_quiz.ends_mid_phrase(option)


def test_soft_line_break_joins_a_paragraph():
    from lxml import etree
    from pptx import Presentation
    from pptx.oxml.ns import qn

    folder = Path(tempfile.mkdtemp(prefix="domiquiz-break-"))
    try:
        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = "Cellular respiration"
        frame = slide.placeholders[1].text_frame
        paragraph = frame.paragraphs[0]
        paragraph.clear()
        paragraph.add_run().text = "Pyruvic acid loses 1 molecule of"
        etree.SubElement(paragraph._p, qn("a:br"))
        paragraph.add_run().text = "carbon dioxide during pyruvate oxidation"
        path = folder / "break.pptx"
        presentation.save(str(path))
        document = domi_quiz.extract_pptx(path)
        fragments = [piece for item in document["slides"] for piece in item["fragments"]]
        joined = " ".join(fragments)
        assert "Pyruvic acid loses 1 molecule of carbon dioxide during pyruvate oxidation" in joined
        assert not any(piece.lower().rstrip(" .").endswith(" of") for piece in fragments)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_keyword_matching_and_junk_filter():
    assert domi_quiz.match_topic("Properties of water include cohesion and adhesion") == (
        "Unit 2",
        "Properties of water",
    )
    assert domi_quiz.match_topic("Ubiquinone delivers electrons during electron transport") == (
        "Unit 4",
        "Cellular respiration",
    )
    assert domi_quiz.match_topic("Office hours are Friday at noon") is None
    assert domi_quiz.is_junk_text("4")
    assert domi_quiz.is_junk_text("Click to add text")
    assert domi_quiz.is_junk_text("Slide 3")
    assert not domi_quiz.is_junk_text("Cohesion: water molecules stick to each other")


def test_bank_path_uses_meipass_when_present():
    folder = Path(tempfile.mkdtemp(prefix="domiquiz-meipass-"))
    previous = getattr(sys, "_MEIPASS", None)
    try:
        bundled = folder / "question_bank.json"
        bundled.write_text("[]", encoding="utf-8")
        sys._MEIPASS = str(folder)
        assert domi_quiz.bank_path() == bundled
    finally:
        if previous is None:
            if hasattr(sys, "_MEIPASS"):
                delattr(sys, "_MEIPASS")
        else:
            sys._MEIPASS = previous
        shutil.rmtree(folder, ignore_errors=True)


def main():
    tests = [value for name, value in globals().items() if name.startswith("test_") and callable(value)]
    failed = 0
    for test in tests:
        try:
            test()
        except Exception:
            failed += 1
            traceback.print_exc()
            print(f"FAIL {test.__name__}")
        else:
            print(f"PASS {test.__name__}")
    print(f"{len(tests) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
