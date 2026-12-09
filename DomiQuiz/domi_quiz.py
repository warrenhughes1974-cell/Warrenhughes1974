"""Domi Quiz: a desktop intro-biology review for Domi's final.

Pure Python 3.10+ and tkinter. The window is created only in main(), so this
module imports cleanly on a headless machine.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sys
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

# Professor's exam counts. A full pass through the bank follows these weights
# because each topic has (weight * 8) built-in questions.
EXAM_TOPICS = (
    ("Unit 1", "Levels of organization", 1),
    ("Unit 1", "Metric system", 2),
    ("Unit 1", "Dimensional analysis", 1),
    ("Unit 1", "Atoms", 6),
    ("Unit 1", "Bonds", 1),
    ("Unit 1", "Periodic chart", 1),
    ("Unit 1", "Organ systems", 1),
    ("Unit 2", "Properties of water", 2),
    ("Unit 2", "pH", 2),
    ("Unit 2", "Dehydration synthesis and hydrolysis", 1),
    ("Unit 2", "Carbohydrates", 1),
    ("Unit 2", "Lipids", 2),
    ("Unit 2", "Proteins", 1),
    ("Unit 2", "Nucleic acids", 2),
    ("Unit 3", "Cell transport", 2),
    ("Unit 3", "Cell organelles", 2),
    ("Unit 3", "Cell/plasma membrane", 2),
    ("Unit 3", "DNA transcription", 3),
    ("Unit 3", "DNA/RNA translation", 3),
    ("Unit 4", "Homeostasis and feedback", 1),
    ("Unit 4", "Mitosis", 2),
    ("Unit 4", "Meiosis", 2),
    ("Unit 4", "Cellular respiration", 4),
    ("Unit 4", "Energy and enzymes", 1),
)

EXAM_WEIGHTS = {(unit, topic): weight for unit, topic, weight in EXAM_TOPICS}
FILTER_ALL = "All topics (exam weighted)"
UNITS = ("Unit 1", "Unit 2", "Unit 3", "Unit 4")

# Phrase, weight. Longer, more specific phrases are worth more.
# A slide is used only when one exam topic clearly wins.
TOPIC_KEYWORDS = {
    ("Unit 1", "Levels of organization"): (
        ("levels of organization", 8),
        ("level of organization", 8),
        ("characteristics of life", 8),
        ("biological organization", 8),
        ("organ system", 4),
        ("biosphere", 4),
    ),
    ("Unit 1", "Metric system"): (
        ("metric system", 8),
        ("metric prefix", 8),
        ("kilometer", 4),
        ("centimeter", 4),
        ("millimeter", 4),
        ("milliliter", 4),
        ("kilogram", 4),
        ("milligram", 4),
        ("kilo", 3),
        ("centi", 3),
        ("milli", 3),
    ),
    ("Unit 1", "Dimensional analysis"): (
        ("dimensional analysis", 8),
        ("conversion factor", 7),
        ("cancel the units", 6),
        ("unit conversion", 5),
    ),
    ("Unit 1", "Atoms"): (
        ("valence electron", 6),
        ("valence shell", 6),
        ("isotope", 6),
        ("cation", 5),
        ("anion", 5),
        ("proton", 3),
        ("neutron", 3),
        ("electron cloud", 4),
    ),
    ("Unit 1", "Bonds"): (
        ("ionic bond", 6),
        ("nonpolar covalent", 6),
        ("polar covalent", 6),
        ("hydrogen bond", 5),
        ("covalent bond", 4),
    ),
    ("Unit 1", "Periodic chart"): (
        ("periodic chart", 8),
        ("periodic table", 8),
        ("element square", 8),
        ("atomic number", 4),
        ("atomic mass", 4),
    ),
    ("Unit 1", "Organ systems"): (
        ("organ system", 5),
        ("respiratory system", 5),
        ("digestive system", 5),
        ("circulatory system", 5),
        ("cardiovascular system", 5),
        ("nervous system", 5),
        ("endocrine system", 5),
        ("skeletal system", 5),
        ("muscular system", 5),
        ("urinary system", 5),
        ("integumentary system", 5),
        ("lymphatic system", 5),
        ("reproductive system", 5),
    ),
    ("Unit 2", "Properties of water"): (
        ("properties of water", 8),
        ("hydrophilic", 6),
        ("hydrophobic", 6),
        ("cohesion", 5),
        ("adhesion", 5),
        ("surface tension", 4),
    ),
    ("Unit 2", "pH"): (
        ("ph scale", 7),
        ("alkaline", 5),
        ("denature", 4),
        ("denatures", 4),
        ("hydrogen ion", 4),
        ("acidic", 3),
        ("neutral", 2),
    ),
    ("Unit 2", "Dehydration synthesis and hydrolysis"): (
        ("dehydration synthesis", 8),
        ("hydrolysis", 6),
        ("condensation reaction", 6),
    ),
    ("Unit 2", "Carbohydrates"): (
        ("carbohydrate", 6),
        ("carbohydrates", 6),
        ("polysaccharide", 5),
        ("glycogen", 5),
        ("cellulose", 5),
        ("chitin", 5),
        ("starch", 4),
    ),
    ("Unit 2", "Lipids"): (
        ("fatty acid", 5),
        ("saturated", 4),
        ("unsaturated", 4),
        ("steroid", 5),
        ("triglyceride", 5),
        ("lipid", 3),
    ),
    ("Unit 2", "Proteins"): (
        ("primary structure", 6),
        ("secondary structure", 6),
        ("tertiary structure", 6),
        ("quaternary structure", 6),
        ("amino acid", 4),
        ("polypeptide", 4),
        ("alpha helix", 5),
        ("beta pleated", 5),
    ),
    ("Unit 2", "Nucleic acids"): (
        ("nucleic acid", 7),
        ("nucleic acids", 7),
        ("deoxyribose", 6),
        ("ribose", 4),
        ("thymine", 4),
        ("uracil", 4),
        ("nucleotide", 4),
        ("double helix", 5),
    ),
    ("Unit 3", "Cell transport"): (
        ("facilitated diffusion", 8),
        ("simple diffusion", 8),
        ("passive diffusion", 7),
        ("osmosis", 5),
        ("active transport", 4),
        ("concentration gradient", 4),
    ),
    ("Unit 3", "Cell organelles"): (
        ("organelle", 5),
        ("organelles", 5),
        ("mitochondria", 4),
        ("mitochondrion", 4),
        ("rough er", 5),
        ("smooth er", 5),
        ("endoplasmic reticulum", 5),
        ("golgi", 5),
        ("lysosome", 5),
        ("chloroplast", 5),
        ("ribosome", 4),
        ("nucleolus", 5),
    ),
    ("Unit 3", "Cell/plasma membrane"): (
        ("plasma membrane", 7),
        ("cell membrane", 6),
        ("phospholipid bilayer", 8),
        ("fluid mosaic", 7),
        ("cholesterol", 4),
        ("phospholipid", 4),
    ),
    ("Unit 3", "DNA transcription"): (
        ("transcription", 7),
        ("rna polymerase", 8),
        ("promoter", 5),
        ("intron", 6),
        ("exon", 6),
        ("splicing", 5),
    ),
    ("Unit 3", "DNA/RNA translation"): (
        ("translation", 6),
        ("trna", 7),
        ("anticodon", 6),
        ("codon", 4),
        ("ribosomal subunit", 6),
        ("start codon", 5),
    ),
    ("Unit 4", "Homeostasis and feedback"): (
        ("homeostasis", 7),
        ("negative feedback", 8),
        ("positive feedback", 8),
    ),
    ("Unit 4", "Mitosis"): (
        ("mitosis", 7),
        ("prophase", 4),
        ("metaphase", 4),
        ("anaphase", 4),
        ("telophase", 4),
        ("cytokinesis", 4),
        ("s phase", 5),
        ("interphase", 3),
    ),
    ("Unit 4", "Meiosis"): (
        ("meiosis", 8),
        ("haploid", 5),
        ("crossing over", 6),
        ("homologous", 4),
        ("gamete", 4),
        ("gametes", 4),
        ("prophase i", 8),
        ("metaphase i", 8),
        ("anaphase i", 8),
        ("telophase i", 8),
        ("prophase ii", 8),
        ("metaphase ii", 8),
        ("anaphase ii", 8),
        ("telophase ii", 8),
    ),
    ("Unit 4", "Cellular respiration"): (
        ("cellular respiration", 8),
        ("glycolysis", 6),
        ("pyruvate oxidation", 7),
        ("citric acid", 6),
        ("krebs", 6),
        ("electron transport", 6),
        ("atp synthase", 6),
        ("ubiquinone", 6),
        ("intermembrane", 5),
    ),
    ("Unit 4", "Energy and enzymes"): (
        ("activation energy", 7),
        ("active site", 6),
        ("enzyme", 5),
        ("enzymes", 5),
        ("substrate", 3),
        ("catalyst", 4),
        ("denatured", 3),
    ),
}


def minimum_questions(weight: int) -> int:
    """Bank minimum: 15 when the exam gives the topic 3 or more items, else 8."""
    return 15 if weight >= 3 else 8


def filter_choices():
    choices = [FILTER_ALL, *UNITS]
    for _unit, topic, _weight in EXAM_TOPICS:
        choices.append(topic)
    return choices


def app_dir() -> Path:
    """Folder next to the exe when frozen, otherwise the folder of this file."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def bank_path() -> Path:
    """question_bank.json inside a PyInstaller bundle, or beside this script."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "question_bank.json"
        if bundled.is_file():
            return bundled
    return Path(__file__).resolve().parent / "question_bank.json"


def validate_question(question: dict) -> bool:
    options = question.get("options")
    if not isinstance(options, list) or len(options) != 4:
        return False
    cleaned = []
    for option in options:
        if not isinstance(option, str):
            return False
        text = option.strip()
        if not text:
            return False
        cleaned.append(text.lower())
    if len(set(cleaned)) != 4:
        return False
    index = question.get("correct_index")
    if isinstance(index, bool) or not isinstance(index, int) or index not in range(4):
        return False
    if not str(question.get("question") or "").strip():
        return False
    if not str(question.get("explanation") or "").strip():
        return False
    if (question.get("unit"), question.get("topic")) not in EXAM_WEIGHTS:
        return False
    return True


def load_question_bank(path=None):
    source = Path(path) if path else bank_path()
    data = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("question_bank.json must contain a list of questions")
    questions = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            continue
        question = {
            "id": f"bank-{index:04d}",
            "source": "bank",
            "unit": item.get("unit"),
            "topic": item.get("topic"),
            "question": str(item.get("question") or "").strip(),
            "options": [str(option).strip() for option in (item.get("options") or [])],
            "correct_index": item.get("correct_index"),
            "explanation": str(item.get("explanation") or "").strip(),
        }
        if validate_question(question):
            questions.append(question)
    return questions


def shuffle_answers(question: dict, rng: random.Random) -> dict:
    """Return a copy with answer choices in a new order. The original is unchanged."""
    options = [str(option) for option in question["options"]]
    correct_text = options[question["correct_index"]]
    rng.shuffle(options)
    shuffled = dict(question)
    shuffled["options"] = options
    shuffled["correct_index"] = options.index(correct_text)
    return shuffled


class QuestionPicker:
    """Serves an endless quiz.

    A question is not repeated until every question in the current filter has
    been used. Topics are chosen with probability proportional to the exam
    counts, and each draw is about 70% bank / 30% slide when both exist.
    """

    def __init__(self, bank, slide_questions=None, rng=None):
        self.rng = rng or random.Random()
        self.bank = list(bank)
        self.slide_questions = list(slide_questions or [])
        self.filter_value = FILTER_ALL
        self.used = set()
        self.last_id = None

    def set_filter(self, value: str) -> None:
        self.filter_value = value or FILTER_ALL
        self.used.clear()
        self.last_id = None

    def set_slide_questions(self, slide_questions) -> None:
        self.slide_questions = list(slide_questions or [])
        self.used = {item_id for item_id in self.used if not str(item_id).startswith("slide-")}

    def pool(self):
        combined = self.bank + self.slide_questions
        value = self.filter_value
        if value == FILTER_ALL:
            return list(combined)
        if value in UNITS:
            return [question for question in combined if question.get("unit") == value]
        return [question for question in combined if question.get("topic") == value]

    def next_question(self):
        pool = self.pool()
        if not pool:
            return None
        unused = [question for question in pool if question["id"] not in self.used]
        if not unused:
            self.used.clear()
            unused = list(pool)
        chosen = self._choose(unused)
        if chosen["id"] == self.last_id and len(unused) > 1:
            others = [question for question in unused if question["id"] != self.last_id]
            chosen = self._choose(others)
        self.used.add(chosen["id"])
        self.last_id = chosen["id"]
        return shuffle_answers(chosen, self.rng)

    def _choose(self, unused):
        by_topic = defaultdict(list)
        for question in unused:
            by_topic[(question.get("unit"), question.get("topic"))].append(question)
        keys = list(by_topic)
        weights = [EXAM_WEIGHTS.get(key, 1) for key in keys]
        topic_key = self.rng.choices(keys, weights=weights, k=1)[0]
        return self._choose_source(by_topic[topic_key])

    def _choose_source(self, group):
        bank = [question for question in group if question.get("source") != "slide"]
        slides = [question for question in group if question.get("source") == "slide"]
        if bank and slides:
            pick_from = bank if self.rng.random() < 0.70 else slides
        elif bank:
            pick_from = bank
        else:
            pick_from = slides
        return self.rng.choice(pick_from)


def clean_text(text: str) -> str:
    text = (text or "").replace("\u00a0", " ").replace("\x0b", " ")
    return " ".join(text.split())


def is_junk_text(text: str) -> bool:
    """Skip slide numbers, placeholder prompts, and tiny fragments."""
    compact = clean_text(text)
    if len(compact) < 8:
        return True
    lowered = compact.lower()
    if "click to add" in lowered or lowered.startswith("click "):
        return True
    if re.fullmatch(r"\d+(\s*/\s*\d+)?", compact):
        return True
    if re.fullmatch(r"(slide|page)\s+\d+", lowered):
        return True
    words = re.findall(r"[A-Za-z0-9']+", compact)
    if len(words) < 2:
        return True
    return False


def _keyword_hit(lowered: str, phrase: str) -> bool:
    return re.search(r"\b" + re.escape(phrase.lower()) + r"\b", lowered) is not None


def match_topic(text: str):
    """Return (unit, topic) when slide text clearly matches one exam topic."""
    lowered = clean_text(text).lower()
    if not lowered:
        return None
    scores = []
    for key, keywords in TOPIC_KEYWORDS.items():
        score = 0
        for phrase, weight in keywords:
            if _keyword_hit(lowered, phrase):
                score += weight
        if score:
            scores.append((score, key))
    if not scores:
        return None
    scores.sort(key=lambda item: item[0], reverse=True)
    best_score, best_key = scores[0]
    second_score = scores[1][0] if len(scores) > 1 else 0
    if best_score < 4:
        return None
    # A tie would tag the slide with an arbitrary topic, so skip it.
    if second_score == best_score:
        return None
    return best_key


def split_term_definition(text: str):
    compact = clean_text(text)
    if is_junk_text(compact) or len(compact) > 280:
        return None
    for separator in (" — ", " – ", " - ", ": "):
        if separator not in compact:
            continue
        left, right = compact.split(separator, 1)
        term = left.strip(" .:-")
        definition = right.strip()
        if not (2 <= len(term) <= 60):
            return None
        if len(definition) < 8 or len(definition.split()) < 2:
            return None
        if not re.search(r"[A-Za-z]", term):
            return None
        if "click to add" in term.lower() or "click to add" in definition.lower():
            return None
        return term, definition
    return None


@dataclass
class _Fragment:
    file_name: str
    slide_number: int
    title: str
    text: str
    topic: tuple


class _SlideQuestionBuilder:
    def __init__(self):
        self._serial = 0
        self._stems = set()

    def build(self, documents):
        fragments = []
        for document in documents:
            file_name = document.get("file_name") or "slides"
            for slide in document.get("slides") or []:
                title = clean_text(slide.get("title") or "")
                number = int(slide.get("number") or 0)
                for raw in slide.get("fragments") or []:
                    text = clean_text(raw)
                    if not text or is_junk_text(text) or len(text) > 280:
                        continue
                    if title and text.lower() == title.lower():
                        continue
                    topic = match_topic(f"{title}\n{text}")
                    if topic is None:
                        continue
                    fragments.append(
                        _Fragment(file_name, number, title, text, topic)
                    )
        questions = []
        questions.extend(self._term_questions(fragments))
        questions.extend(self._blank_questions(fragments))
        questions.extend(self._belongs_questions(fragments))
        return questions

    def _term_questions(self, fragments):
        pairs = []
        for fragment in fragments:
            split = split_term_definition(fragment.text)
            if split:
                pairs.append((fragment, split[0], split[1]))
        made = []
        for fragment, term, definition in pairs:
            distractors = []
            for other, other_term, other_def in pairs:
                if other_def.lower() == definition.lower():
                    continue
                if other_term.lower() == term.lower():
                    continue
                if re.search(r"\b" + re.escape(term.lower()) + r"\b", other_def.lower()):
                    continue
                distractors.append(other_def)
            question = self._make(
                fragment,
                f'Which definition matches "{term}"?',
                definition,
                distractors,
                f"{term} means {definition}.",
            )
            if question:
                made.append(question)
        return made

    def _blank_questions(self, fragments):
        pairs = []
        for fragment in fragments:
            split = split_term_definition(fragment.text)
            if split:
                pairs.append((fragment, split[0], split[1]))
        made = []
        for fragment, term, definition in pairs:
            distractors = [other_term for _f, other_term, _d in pairs if other_term.lower() != term.lower()]
            question = self._make(
                fragment,
                f"Fill in the blank: _____ — {definition}",
                term,
                distractors,
                f"The blank is filled by {term}, which means {definition}.",
            )
            if question:
                made.append(question)
        return made

    def _belongs_questions(self, fragments):
        groups = defaultdict(list)
        for fragment in fragments:
            if not fragment.title or is_junk_text(fragment.title):
                continue
            groups[(fragment.file_name, fragment.slide_number, fragment.title)].append(fragment)
        made = []
        for (_file_name, _number, title), group in groups.items():
            topic = match_topic(title) or group[0].topic
            if topic is None:
                continue
            correct_fragment = group[0]
            others = []
            fallback = []
            for fragment in fragments:
                if fragment.file_name == correct_fragment.file_name and fragment.slide_number == correct_fragment.slide_number:
                    continue
                if fragment.text.lower() == correct_fragment.text.lower():
                    continue
                fallback.append(fragment.text)
                if fragment.topic != topic:
                    others.append(fragment.text)
            distractors = others or fallback
            question = self._make(
                correct_fragment,
                f'Which of the following belongs under "{title}"?',
                correct_fragment.text,
                distractors,
                f'This item is on the slide titled "{title}".',
            )
            if question:
                made.append(question)
        return made

    def _make(self, fragment, stem, correct, distractors, why):
        stem_key = stem.strip().lower()
        if stem_key in self._stems:
            return None
        options, index = self._options(correct, distractors)
        if options is None:
            return None
        self._stems.add(stem_key)
        self._serial += 1
        digest = hashlib.sha1(f"{fragment.file_name}|{fragment.slide_number}|{stem}".encode("utf-8")).hexdigest()[:8]
        explanation = (
            f"{why} "
            f'Slide text: "{fragment.text}". '
            f"Source: {fragment.file_name}, slide {fragment.slide_number}."
        )
        question = {
            "id": f"slide-{self._serial}-{digest}",
            "source": "slide",
            "unit": fragment.topic[0],
            "topic": fragment.topic[1],
            "question": stem,
            "options": options,
            "correct_index": index,
            "explanation": explanation,
            "slide_file": fragment.file_name,
            "slide_number": fragment.slide_number,
            "slide_text": fragment.text,
        }
        if not validate_question(question):
            return None
        return question

    def _options(self, correct, distractors):
        correct = clean_text(correct)
        if not correct:
            return None, None
        chosen = []
        seen = {correct.lower()}
        for candidate in distractors:
            text = clean_text(str(candidate))
            key = text.lower()
            if not text or key in seen or len(text) > 280:
                continue
            seen.add(key)
            chosen.append(text)
            if len(chosen) == 3:
                break
        if len(chosen) < 3:
            return None, None
        index = self._serial % 4
        options = list(chosen)
        options.insert(index, correct)
        return options, index


def generate_slide_questions(documents):
    """Build multiple-choice items from extracted slide documents."""
    try:
        return _SlideQuestionBuilder().build(documents or [])
    except Exception:
        return []


def _iter_shapes(shapes):
    for shape in shapes:
        yield shape
        try:
            from pptx.enum.shapes import MSO_SHAPE_TYPE

            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                yield from _iter_shapes(shape.shapes)
        except Exception:
            continue


def extract_pptx(path: Path):
    """Pull titles, bullets, tables, and notes. Raises if the file is unreadable."""
    from pptx import Presentation

    presentation = Presentation(str(path))
    slides_out = []
    for number, slide in enumerate(presentation.slides, start=1):
        title = ""
        try:
            if slide.shapes.title is not None and slide.shapes.title.text:
                title = clean_text(slide.shapes.title.text)
        except Exception:
            title = ""
        fragments = []
        try:
            shapes = list(slide.shapes)
        except Exception:
            shapes = []
        for shape in _iter_shapes(shapes):
            try:
                if getattr(shape, "has_table", False):
                    for row in shape.table.rows:
                        cells = [clean_text(cell.text or "") for cell in row.cells]
                        if len(cells) >= 2 and cells[0] and cells[1] and cells[0] != cells[1]:
                            fragments.append(f"{cells[0]}: {cells[1]}")
                        else:
                            fragments.extend(cell for cell in cells if cell)
                    continue
            except Exception:
                pass
            try:
                if getattr(shape, "has_text_frame", False):
                    for paragraph in shape.text_frame.paragraphs:
                        text = clean_text(paragraph.text or "")
                        if text:
                            fragments.append(text)
            except Exception:
                continue
        try:
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
                notes = slide.notes_slide.notes_text_frame.text or ""
                for line in notes.splitlines():
                    cleaned = clean_text(line)
                    if cleaned:
                        fragments.append(cleaned)
        except Exception:
            pass
        unique = []
        seen = set()
        for fragment in fragments:
            key = fragment.lower()
            if key in seen:
                continue
            seen.add(key)
            unique.append(fragment)
        slides_out.append({"number": number, "title": title, "fragments": unique})
    return {"file_name": Path(path).name, "slides": slides_out}


def questions_from_pptx(path):
    """Read one .pptx and return exam-topic questions. A bad file yields []."""
    try:
        document = extract_pptx(Path(path))
    except Exception:
        return []
    return generate_slide_questions([document])


def file_signature(path: Path):
    size = path.stat().st_size
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return (size, digest.hexdigest())


def convert_ppt_to_pptx(ppt_path: Path):
    """On Windows, convert a legacy .ppt with PowerPoint into the local cache.

    Returns the new .pptx path, or None when conversion is unavailable or fails.
    """
    if sys.platform != "win32":
        return None
    try:
        import win32com.client  # type: ignore
    except Exception:
        return None
    local = os.environ.get("LOCALAPPDATA")
    if local:
        cache = Path(local) / "DomiQuiz" / "cache"
    else:
        cache = Path.home() / "AppData" / "Local" / "DomiQuiz" / "cache"
    powerpoint = None
    presentation = None
    try:
        cache.mkdir(parents=True, exist_ok=True)
        destination = cache / f"{ppt_path.stem}.pptx"
        powerpoint = win32com.client.Dispatch("PowerPoint.Application")
        presentation = powerpoint.Presentations.Open(
            str(Path(ppt_path).resolve()),
            True,   # ReadOnly
            False,  # Untitled
            False,  # WithWindow
        )
        presentation.SaveAs(str(destination.resolve()), 24)  # ppSaveAsOpenXMLPresentation
        presentation.Close()
        presentation = None
        powerpoint.Quit()
        powerpoint = None
        if destination.is_file():
            return destination
    except Exception:
        try:
            if presentation is not None:
                presentation.Close()
        except Exception:
            pass
        try:
            if powerpoint is not None:
                powerpoint.Quit()
        except Exception:
            pass
    return None


def default_slide_directories():
    """Downloads, OneDrive Downloads when that folder exists, and a local slides folder.

    No drive letters are hard-coded. OneDrive is discovered from environment
    variables and from folder names in the user profile.
    """
    found = []
    home = Path.home()
    downloads = home / "Downloads"
    if downloads.is_dir():
        found.append(downloads)
    for key, value in os.environ.items():
        if not key.lower().startswith("onedrive") or not value:
            continue
        candidate = Path(value) / "Downloads"
        if candidate.is_dir():
            found.append(candidate)
    try:
        for child in home.iterdir():
            try:
                if child.is_dir() and "onedrive" in child.name.lower():
                    candidate = child / "Downloads"
                    if candidate.is_dir():
                        found.append(candidate)
            except OSError:
                continue
    except OSError:
        pass
    beside_app = app_dir() / "slides"
    if beside_app.is_dir():
        found.append(beside_app)
    unique = []
    seen = set()
    for directory in found:
        try:
            marker = str(directory.resolve()).lower()
        except OSError:
            continue
        if marker in seen:
            continue
        seen.add(marker)
        unique.append(directory)
    return unique


@dataclass
class SlideScan:
    questions: list = field(default_factory=list)
    files_read: int = 0
    skipped: list = field(default_factory=list)


def _presentation_files(directories):
    pptx_files = []
    ppt_files = []
    seen_paths = set()
    for directory in directories:
        try:
            if not Path(directory).is_dir():
                continue
            entries = list(Path(directory).iterdir())
        except OSError:
            continue
        for path in entries:
            try:
                if not path.is_file() or path.name.startswith("~$"):
                    continue
                marker = str(path.resolve()).lower()
            except OSError:
                continue
            if marker in seen_paths:
                continue
            seen_paths.add(marker)
            suffix = path.suffix.lower()
            if suffix == ".pptx":
                pptx_files.append(path)
            elif suffix == ".ppt":
                ppt_files.append(path)
    return pptx_files, ppt_files


def scan_slides(directories=None) -> SlideScan:
    """Read every .pptx and .ppt in the given folders. Never raises."""
    try:
        return _scan_slides(directories)
    except Exception as exc:
        return SlideScan(skipped=[f"Slide scan failed ({exc})"])


def _scan_slides(directories=None) -> SlideScan:
    if directories is None:
        directories = default_slide_directories()
    pptx_files, ppt_files = _presentation_files(directories)
    skipped = []
    unique_pptx = []
    signatures = set()

    def remember(path: Path) -> bool:
        try:
            signature = file_signature(path)
        except OSError:
            skipped.append(f"{path.name} (could not read)")
            return False
        if signature in signatures:
            return False
        signatures.add(signature)
        return True

    for path in pptx_files:
        if remember(path):
            unique_pptx.append(path)
    for path in ppt_files:
        try:
            signature = file_signature(path)
        except OSError:
            skipped.append(f"{path.name} (could not read)")
            continue
        if signature in signatures:
            continue
        converted = None
        try:
            converted = convert_ppt_to_pptx(path)
        except Exception:
            converted = None
        if converted is None or not Path(converted).is_file():
            skipped.append(path.name)
            continue
        if not remember(converted):
            signatures.add(signature)
            continue
        signatures.add(signature)
        unique_pptx.append(Path(converted))

    documents = []
    files_read = 0
    for path in unique_pptx:
        try:
            documents.append(extract_pptx(path))
            files_read += 1
        except Exception:
            skipped.append(path.name)
    return SlideScan(
        questions=generate_slide_questions(documents),
        files_read=files_read,
        skipped=skipped,
    )


class QuizApp:
    """Tkinter interface. Constructed from main() after a root window exists."""

    def __init__(self, root):
        import tkinter as tk
        from tkinter import font as tkfont
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.rng = random.Random()
        families = set(tkfont.families())
        self.font = "TkDefaultFont"
        for name in ("Segoe UI", "Calibri", "Arial", "DejaVu Sans", "Liberation Sans"):
            if name in families:
                self.font = name
                break

        self.correct_count = 0
        self.attempts = 0
        self.streak = 0
        self.topic_stats = {}
        self.current = None
        self.locked = False
        self._scanning = False
        self._anim = None
        self._anim_token = 0
        self._celebrate_until = 0.0
        self.canvas = None
        self.bits = []

        try:
            bank = load_question_bank()
        except Exception as exc:
            bank = []
            self._bank_error = str(exc)
        else:
            self._bank_error = ""
        self.picker = QuestionPicker(bank, [], self.rng)

        self._build(root)
        root.bind_all("<Key>", self.on_key)
        root.bind("<Configure>", self.on_resize)
        if self._bank_error:
            self.status_var.set("Could not load the question bank: " + self._bank_error)
        self.show_next()
        self.reload_slides()

    def _build(self, root):
        tk = self.tk
        bg = "#F4F0FF"
        root.configure(bg=bg)
        root.title("Domi Quiz")

        header = tk.Frame(root, bg="#5E35B1")
        header.pack(fill="x")
        tk.Label(
            header, text="Domi Quiz", font=(self.font, 28, "bold"),
            bg="#5E35B1", fg="white",
        ).pack(side="left", padx=18, pady=(12, 0))
        tk.Label(
            header, text="Intro biology final", font=(self.font, 14),
            bg="#5E35B1", fg="#E1BEE7",
        ).pack(side="left", padx=4, pady=(22, 0))

        stats = tk.Frame(header, bg="#5E35B1")
        stats.pack(side="right", padx=18, pady=10)
        self.score_var = tk.StringVar(value="Score: 0/0")
        self.streak_var = tk.StringVar(value="Streak: 0")
        self.score_label = tk.Label(
            stats, textvariable=self.score_var, font=(self.font, 18, "bold"),
            bg="#5E35B1", fg="#FFE082",
        )
        self.score_label.pack(anchor="e")
        self.streak_label = tk.Label(
            stats, textvariable=self.streak_var, font=(self.font, 18, "bold"),
            bg="#5E35B1", fg="white",
        )
        self.streak_label.pack(anchor="e")

        controls = tk.Frame(root, bg=bg)
        controls.pack(fill="x", padx=16, pady=(10, 0))
        tk.Label(controls, text="Topics", font=(self.font, 14, "bold"), bg=bg, fg="#4527A0").pack(side="left")
        self.filter_var = tk.StringVar(value=FILTER_ALL)
        self.combo = self.ttk.Combobox(
            controls, textvariable=self.filter_var, values=filter_choices(),
            state="readonly", font=(self.font, 14), width=38,
        )
        self.combo.pack(side="left", padx=8)
        self.combo.bind("<<ComboboxSelected>>", self.on_filter)
        tk.Button(
            controls, text="Reload slides", command=self.reload_slides,
            font=(self.font, 14, "bold"), bg="#FFD54F", fg="#4E342E",
            activebackground="#FFCA28", relief="flat", padx=12, pady=6, cursor="hand2",
        ).pack(side="left", padx=8)
        tk.Label(
            controls, text="Keys: 1-4 or A-D, Enter for next",
            font=(self.font, 12), bg=bg, fg="#6A1B9A",
        ).pack(side="left", padx=8)

        self.status_var = tk.StringVar(value="Looking for lecture slides...")
        self.status_label = tk.Label(
            root, textvariable=self.status_var, font=(self.font, 12),
            bg=bg, fg="#4527A0", anchor="w", justify="left", wraplength=900,
        )
        self.status_label.pack(fill="x", padx=18, pady=(6, 0))

        self.meta_var = tk.StringVar(value="")
        self.meta_label = tk.Label(
            root, textvariable=self.meta_var, font=(self.font, 13, "bold"),
            bg=bg, fg="#00897B", anchor="w",
        )
        self.meta_label.pack(fill="x", padx=18, pady=(8, 0))

        self.question_card = tk.Frame(root, bg="white", highlightbackground="#B39DDB", highlightthickness=2)
        self.question_card.pack(fill="x", padx=16, pady=8)
        self.question_label = tk.Label(
            self.question_card, text="", font=(self.font, 22, "bold"),
            bg="white", fg="#311B92", wraplength=960, justify="left", anchor="w", padx=16, pady=16,
        )
        self.question_label.pack(fill="x")

        self.buttons = []
        for index in range(4):
            button = tk.Button(
                root, text="", font=(self.font, 16), anchor="w", justify="left",
                wraplength=940, bg="#FFFFFF", fg="#1A237E",
                activebackground="#EDE7F6", activeforeground="#1A237E",
                relief="flat", highlightthickness=2, highlightbackground="#D1C4E9",
                padx=14, pady=10, cursor="hand2",
                command=lambda index=index: self.choose(index),
            )
            button.pack(fill="x", padx=16, pady=4)
            self.buttons.append(button)

        self.explain_label = tk.Label(
            root, text="", font=(self.font, 15), bg=bg, fg="#263238",
            wraplength=960, justify="left", anchor="w",
        )
        self.explain_label.pack(fill="x", padx=20, pady=(6, 2))

        tk.Button(
            root, text="Next question", command=self.show_next,
            font=(self.font, 16, "bold"), bg="#7E57C2", fg="white",
            activebackground="#5E35B1", activeforeground="white",
            relief="flat", padx=18, pady=8, cursor="hand2",
        ).pack(pady=4)

        topic_frame = tk.Frame(root, bg="#EDE7F6")
        topic_frame.pack(fill="both", expand=True, padx=16, pady=(4, 12))
        tk.Label(
            topic_frame, text="Topic scores (weakest first)",
            font=(self.font, 13, "bold"), bg="#EDE7F6", fg="#4A148C",
        ).pack(anchor="w", padx=8, pady=(6, 0))
        body = tk.Frame(topic_frame, bg="#EDE7F6")
        body.pack(fill="both", expand=True, padx=8, pady=6)
        self.topic_box = tk.Text(
            body, height=6, font=(self.font, 12), bg="#EDE7F6", fg="#311B92",
            relief="flat", wrap="word",
        )
        scroll = tk.Scrollbar(body, command=self.topic_box.yview)
        self.topic_box.configure(yscrollcommand=scroll.set, state="disabled")
        scroll.pack(side="right", fill="y")
        self.topic_box.pack(side="left", fill="both", expand=True)
        self._refresh_topic_box()

    def on_resize(self, event):
        if event.widget is not self.root:
            return
        width = max(420, event.width - 90)
        self.question_label.configure(wraplength=width)
        self.explain_label.configure(wraplength=width)
        self.status_label.configure(wraplength=max(300, event.width - 40))
        for button in self.buttons:
            button.configure(wraplength=max(300, width - 30))

    def on_filter(self, _event=None):
        self.picker.set_filter(self.filter_var.get())
        self.show_next()

    def on_key(self, event):
        focus = self.root.focus_get()
        key = (event.keysym or "").lower()
        if focus is self.combo and key not in {"return", "kp_enter"}:
            return None
        choose_map = {
            "1": 0, "2": 1, "3": 2, "4": 3,
            "a": 0, "b": 1, "c": 2, "d": 3,
            "kp_1": 0, "kp_2": 1, "kp_3": 2, "kp_4": 3,
        }
        if key in choose_map:
            self.choose(choose_map[key])
            return "break"
        if key in {"return", "kp_enter"}:
            self.show_next()
            return "break"
        return None

    def reload_slides(self):
        if self._scanning:
            return
        self._scanning = True
        self.status_var.set("Reading lecture slides...")
        threading.Thread(target=self._scan_worker, daemon=True).start()

    def _scan_worker(self):
        result = scan_slides()
        try:
            self.root.after(0, lambda result=result: self._apply_scan(result))
        except Exception:
            self._scanning = False

    def _apply_scan(self, result: SlideScan):
        self._scanning = False
        try:
            if not self.root.winfo_exists():
                return
        except Exception:
            return
        self.picker.set_slide_questions(result.questions)
        parts = [f"Slide questions: {len(result.questions)} from {result.files_read} file(s)."]
        if result.skipped:
            shown = ", ".join(result.skipped[:6])
            extra = "" if len(result.skipped) <= 6 else f" (+{len(result.skipped) - 6} more)"
            parts.append("Could not use: " + shown + extra)
        elif result.files_read == 0:
            parts.append("No lecture slides found in Downloads or the slides folder. Using the built-in bank.")
        self.status_var.set(" ".join(parts))

    def show_next(self):
        self._hide_celebration()
        question = self.picker.next_question()
        self.current = question
        self.locked = False
        self.explain_label.configure(text="")
        if question is None:
            self.meta_var.set("")
            self.question_label.configure(text="No questions in this topic yet. Try All topics, or press Reload slides.")
            for button in self.buttons:
                button.configure(text="", bg="#FFFFFF", fg="#1A237E", activebackground="#EDE7F6")
            return
        origin = "From your slides" if question.get("source") == "slide" else "Study bank"
        self.meta_var.set(f"{origin}    ·    {question['unit']}    ·    {question['topic']}")
        self.question_label.configure(text=question["question"])
        for index, option in enumerate(question["options"]):
            self.buttons[index].configure(
                text=f"{'ABCD'[index]}.   {option}",
                bg="#FFFFFF", fg="#1A237E",
                activebackground="#EDE7F6", activeforeground="#1A237E",
            )

    def choose(self, index: int):
        if self.locked or self.current is None:
            return
        if index < 0 or index > 3:
            return
        self.locked = True
        question = self.current
        correct_index = question["correct_index"]
        self.attempts += 1
        topic = question["topic"]
        stats = self.topic_stats.setdefault(topic, [0, 0])
        stats[1] += 1
        if index == correct_index:
            stats[0] += 1
            self.correct_count += 1
            self.streak += 1
            self._mark_buttons(correct_index, None)
            if self.streak >= 5 and self.streak % 5 == 0:
                message = f"GOOD JOB DOMI! {self.streak} IN A ROW!"
                burst = 140
            else:
                message = "GOOD JOB DOMI!"
                burst = 80
            self.explain_label.configure(text=question["explanation"])
            self._refresh_stats()
            self.celebrate(message, burst)
        else:
            self.streak = 0
            self._mark_buttons(correct_index, index)
            self.explain_label.configure(text=question["explanation"])
            self._refresh_stats()

    def _mark_buttons(self, correct_index, chosen):
        for index, button in enumerate(self.buttons):
            if index == correct_index:
                button.configure(bg="#66BB6A", fg="#1B5E20", activebackground="#66BB6A", activeforeground="#1B5E20")
            elif chosen is not None and index == chosen:
                button.configure(bg="#EF5350", fg="#B71C1C", activebackground="#EF5350", activeforeground="#B71C1C")
            else:
                button.configure(bg="#ECEFF1", fg="#546E7A", activebackground="#ECEFF1", activeforeground="#546E7A")

    def _refresh_stats(self):
        percent = (100.0 * self.correct_count / self.attempts) if self.attempts else 0
        self.score_var.set(f"Score: {self.correct_count}/{self.attempts} ({percent:.0f}%)")
        self.streak_var.set(f"Streak: {self.streak}")
        color = "#FFE082" if self.streak >= 5 else "white"
        self.streak_label.configure(fg=color)
        self._refresh_topic_box()

    def _refresh_topic_box(self):
        rows = []
        for topic, (ok, count) in self.topic_stats.items():
            accuracy = (ok / count) if count else 0
            rows.append((accuracy, -count, topic, ok, count))
        rows.sort()
        lines = []
        for accuracy, _neg, topic, ok, count in rows:
            note = ""
            if count >= 2 and accuracy < 0.70:
                note = "   — practice this"
            lines.append(f"{topic}: {ok}/{count} ({accuracy:.0%}){note}")
        text = "\n".join(lines) if lines else "Answer a few questions and weak topics will show up here."
        self.topic_box.configure(state="normal")
        self.topic_box.delete("1.0", "end")
        self.topic_box.insert("1.0", text)
        self.topic_box.configure(state="disabled")

    def celebrate(self, message: str, burst: int):
        import time

        self._hide_celebration()
        tk = self.tk
        self.canvas = tk.Canvas(self.root, height=168, bg="#FFF8E1", highlightthickness=0)
        self.canvas.pack(fill="x", padx=16, pady=(8, 0), before=self.meta_label)
        self.canvas.update_idletasks()
        width = max(self.canvas.winfo_width(), 640)
        self.canvas.create_text(
            width // 2, 34, text=message,
            font=(self.font, 32, "bold"), fill="#E65100",
        )
        self.bits = []
        colors = ["#FF4081", "#FFD600", "#00E5FF", "#76FF03", "#FF6E40", "#E040FB", "#FFAB00", "#18FFFF", "#F50057"]
        glyphs = ("★", "✦", "✶", "✸", "●")
        for _ in range(burst):
            x = self.rng.randint(12, max(13, width - 12))
            y = self.rng.randint(-80, 16)
            size = self.rng.randint(14, 28)
            item = self.canvas.create_text(
                x, y, text=self.rng.choice(glyphs),
                fill=self.rng.choice(colors), font=(self.font, size, "bold"),
            )
            self.bits.append({
                "item": item,
                "vx": self.rng.uniform(-1.4, 1.4),
                "vy": self.rng.uniform(2.2, 5.8),
            })
        self._anim_token += 1
        token = self._anim_token
        self._celebrate_until = time.time() + 2.0
        self._animate(token)

    def _animate(self, token: int):
        import time

        if token != self._anim_token or self.canvas is None:
            return
        if time.time() >= self._celebrate_until:
            for bit in self.bits:
                self.canvas.delete(bit["item"])
            self.bits = []
            self._anim = None
            return
        width = max(self.canvas.winfo_width(), 640)
        height = 168
        for bit in self.bits:
            self.canvas.move(bit["item"], bit["vx"], bit["vy"])
            coords = self.canvas.coords(bit["item"])
            if len(coords) < 2:
                continue
            _x, y = coords
            if y > height + 16:
                self.canvas.coords(bit["item"], self.rng.randint(12, max(13, width - 12)), -12)
        self._anim = self.root.after(30, lambda token=token: self._animate(token))

    def _hide_celebration(self):
        self._anim_token += 1
        if self._anim is not None:
            try:
                self.root.after_cancel(self._anim)
            except Exception:
                pass
            self._anim = None
        self.bits = []
        if self.canvas is not None:
            try:
                self.canvas.destroy()
            except Exception:
                pass
            self.canvas = None


def main():
    try:
        import tkinter as tk
    except ImportError:
        print("Tkinter is required. On Windows it is included with Python.")
        print("Reinstall Python and include tcl/tk, then run this program again.")
        raise SystemExit(1)
    root = tk.Tk()
    root.geometry("1080x780")
    root.minsize(800, 600)
    QuizApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
