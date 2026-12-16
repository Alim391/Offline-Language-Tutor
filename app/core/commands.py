"""Recognising spoken commands such as "stop" in any of the supported languages."""
import re
import unicodedata

from app.config import VOICE_EXIT_PHRASES


def normalize(text: str) -> str:
    """Lowercase, drop punctuation and apostrophes, so 'Stop.' matches 'stop'
    and "To'xta" matches 'Toʻxta'."""
    text = text.lower().replace("ʻ", "").replace("ʼ", "").replace("‘", "").replace("’", "").replace("'", "")
    kept = [ch for ch in text if ch.isalnum() or ch.isspace() or unicodedata.category(ch).startswith("M")]
    return " ".join("".join(kept).split())


_EXIT = {normalize(phrase) for phrase in VOICE_EXIT_PHRASES}


def is_exit_phrase(text: str) -> bool:
    """True if the whole utterance is one of the exit phrases."""
    return normalize(text) in _EXIT


# ---- "add this to my dictionary" -----------------------------------------------------------
#
# A command is a phrase with a dictionary word ("dictionary", "словарь", "词典"...) and an
# "add/save/write down" word, in any of the ten languages; a very short phrase with only
# the dictionary word ("в словарь!", "to the dictionary") counts too. What is left after
# the command words is the word to add ("добавь bench в словарь" -> "bench"); nothing left
# means "the word we were just talking about".

DICTIONARY_WORDS = [
    # English
    "dictionary", "vocabulary", "vocab", "word list", "wordlist", "glossary",
    # Russian
    "словарь", "словарик", "словаре", "словарю", "словарём", "словарем", "словаря", "словарик",
    # Spanish
    "diccionario", "vocabulario", "glosario",
    # French
    "dictionnaire", "vocabulaire", "lexique",
    # Portuguese
    "dicionário", "dicionario", "vocabulário", "vocabulario", "glossário",
    # Indonesian
    "kamus", "kosakata", "daftar kata",
    # Chinese
    "词典", "字典", "生词本", "单词本", "词汇本", "生词表",
    # Hindi
    "शब्दकोश", "डिक्शनरी", "शब्दावली",
    # Bengali
    "অভিধান", "ডিকশনারি", "শব্দভান্ডার", "শব্দতালিকা",
    # Arabic
    "القاموس", "قاموس", "قاموسي", "المفردات", "مفرداتي",
]

ADD_WORDS = [
    # English
    "add", "save", "put", "write down", "write", "note down", "note", "remember", "store", "keep", "include",
    # Russian
    "добавь", "добавьте", "добавить", "добавлю", "добавим", "запиши", "запишите", "записать", "сохрани",
    "сохраните", "сохранить", "занеси", "занесите", "внеси", "внесите", "положи", "кинь", "отправь", "запомни",
    # Spanish
    "añade", "añadir", "añada", "agrega", "agregar", "agregue", "guarda", "guardar", "guarde", "apunta",
    "apuntar", "anota", "anotar", "pon", "poner", "mete", "incluye",
    # French
    "ajoute", "ajouter", "ajoutez", "enregistre", "enregistrer", "enregistrez", "note", "notez", "mets",
    "mettre", "mettez", "garde", "gardez", "sauvegarde", "rajoute",
    # Portuguese
    "adicione", "adiciona", "adicionar", "acrescente", "acrescenta", "coloque", "coloca", "colocar", "guarde",
    "guarda", "salve", "salva", "salvar", "anote", "anota", "põe", "ponha", "bota",
    # Indonesian
    "tambahkan", "tambah", "simpan", "simpankan", "catat", "catatkan", "masukkan", "masukin", "taruh",
    # Chinese
    "保存到", "保存在", "添加到", "加入到", "记录到", "收藏到", "加到", "加入", "添加", "加进", "存到", "存入",
    "存在", "保存", "记到", "记在", "记下", "记录", "放进", "放到", "放在", "收藏", "加",
    # Hindi
    "जोड़ो", "जोड़ें", "जोड़ दो", "जोड़", "डालो", "डाल दो", "सेव करो", "सेव", "लिखो", "लिख लो", "रखो", "सहेजो",
    # Bengali
    "যোগ করো", "যোগ করুন", "যোগ কর", "যোগ", "রাখো", "রাখুন", "সেভ করো", "সেভ", "লিখে রাখো", "লিখে রাখুন", "লিখে নাও", "যুক্ত করো",
    # Arabic
    "أضف", "اضف", "أضيفي", "أضيف", "ضع", "ضعي", "احفظ", "إحفظ", "احفظي", "سجل", "سجّل", "اكتب",
]

FILLER_WORDS = [
    # English
    "this", "that", "it", "the", "word", "words", "phrase", "expression", "to", "into", "in", "my", "our", "please",
    "a", "an", "me", "for", "can", "you", "could", "would", "new", "list", "pls", "now", "too", "also",
    # Russian
    "в", "во", "мой", "моё", "мою", "это", "этот", "эту", "эта", "его", "её", "ее", "слово", "слова", "фразу",
    "выражение", "пожалуйста", "мне", "туда", "тоже", "можешь", "можете", "давай", "плиз", "новое", "сюда",
    # Spanish
    "esto", "esta", "este", "eso", "esa", "ese", "la", "el", "palabra", "frase", "expresión", "al", "a", "en", "mi",
    "por", "favor", "lo", "puedes", "también", "nueva",
    # French
    "ce", "cette", "ça", "ca", "mot", "le", "la", "l", "au", "à", "a", "dans", "mon", "ma", "s'il", "te", "vous",
    "plaît", "plait", "stp", "svp", "expression", "aussi", "peux", "tu",
    # Portuguese
    "isso", "isto", "essa", "esta", "esse", "este", "palavra", "a", "o", "ao", "no", "na", "meu", "minha", "por",
    "favor", "expressão", "também", "pode",
    # Indonesian
    "ini", "itu", "kata", "ke", "dalam", "saya", "tolong", "dong", "ya", "di", "juga", "kalimat", "baru",
    # Hindi
    "इसे", "यह", "ये", "इस", "उसे", "शब्द", "को", "में", "मेरे", "मेरी", "मेरा", "कृपया", "दो", "करो", "करें", "भी", "नया",
    # Bengali
    "এটা", "এটি", "এই", "ওটা", "শব্দ", "শব্দটা", "শব্দটি", "আমার", "দয়া", "করে", "প্লিজ", "টা", "টি", "ও", "নতুন",
    # Arabic
    "هذه", "هذا", "الكلمة", "كلمة", "إلى", "الى", "في", "من", "فضلك", "لو", "سمحت", "لي", "أيضا", "أيضًا",
]
CHINESE_FILLERS = ["请", "帮我", "把", "这个", "那个", "这", "那", "词", "单词", "生词", "里", "中", "吧", "我的", "一下", "给我", "也"]
NO_SPACE_SCRIPTS = re.compile(r"[一-鿿]")


def _norm_cmd(text: str) -> str:
    text = re.sub(r"[«»\"“”„.,!?¿¡;:()\[\]，。！？、]", " ", text.lower())
    return " ".join(text.split())


def _has(phrase: str, text: str) -> bool:
    if NO_SPACE_SCRIPTS.search(phrase) or not re.search(r"\w", phrase[:1] or "x"):
        return phrase in text
    # whole words for alphabetic scripts; Indic and Arabic phrases are matched as text
    if re.search(r"[ऀ-৿؀-ۿ]", phrase):
        return phrase in text
    return re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text) is not None


def parse_add_word(text: str) -> tuple[bool, str | None]:
    """("добавь bench в словарь") -> (True, "bench"); ("добавь это в словарь") -> (True, None);
    an ordinary sentence -> (False, None)."""
    quoted = re.search(r"[«\"“„]([^«»\"“”„]{1,60})[»\"”“]", text)
    norm = _norm_cmd(text)
    if not norm:
        return False, None
    has_dict = any(_has(w, norm) for w in DICTIONARY_WORDS)
    if not has_dict:
        return False, None
    has_add = any(_has(w, norm) for w in ADD_WORDS)
    if not has_add and len(norm.split()) > 3 and not NO_SPACE_SCRIPTS.search(norm):
        return False, None              # "I bought a new dictionary" is not a command
    if quoted:
        return True, quoted.group(1).strip()

    rest = norm
    for phrase in sorted(DICTIONARY_WORDS + ADD_WORDS + CHINESE_FILLERS, key=len, reverse=True):
        if NO_SPACE_SCRIPTS.search(phrase) or re.search(r"[ऀ-৿؀-ۿ]", phrase):
            rest = rest.replace(phrase, " ")
        else:
            rest = re.sub(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", " ", rest)
    fillers = set(FILLER_WORDS)
    words = [re.sub(r"^(l|d|qu|j|m|t|s|c|n)['’]", "", w).strip("'’‘") for w in rest.split()]   # French l'…
    words = [w for w in words if w and w not in fillers and not re.fullmatch(r"(l|d|qu)['’]?", w)]
    # leftovers of grammar (a Bengali/Hindi ending without its word) are not a word
    words = [w for w in words if any(unicodedata.category(ch).startswith("L") for ch in w)]
    if not words or len(words) > 4:
        return True, None
    return True, " ".join(words)
