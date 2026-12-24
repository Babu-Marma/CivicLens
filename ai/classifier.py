"""Rule-based complaint classifier (Bangla, English, Banglish)."""
import re
import unicodedata

def _norm(text):
    return unicodedata.normalize("NFC", (text or "").lower())

CATEGORIES = {
    "Water Supply": "water pani পানি পানী জল wasa ওয়াসা",
    "Electricity": "electricity electric bidyut biddut current loadshedding transformer বিদ্যুৎ কারেন্ট লোডশেডিং ট্রান্সফরমার",
    "Road & Transport": "road rasta pothole gorto traffic jam রাস্তা সড়ক গর্ত যাতায়াত যানজট",
    "Sanitation": "garbage waste drain drainage sewer moyla aborjona ময়লা আবর্জনা ড্রেন নর্দমা জলাবদ্ধ",
    "Public Safety": "theft robbery harassment unsafe churi chintai চুরি ছিনতাই ডাকাতি নিরাপত্তা হয়রানি",
    "Healthcare": "hospital doctor clinic medicine haspatal হাসপাতাল চিকিৎসা ডাক্তার ঔষধ ওষুধ",
}
HIGH = ("emergency urgent danger dangerous severe critical death accident fire joruri bipod agun "
        "জরুরি জরুরী বিপদ বিপজ্জনক মৃত্যু দুর্ঘটনা আগুন গুরুতর")
MEDIUM = ("problem damage damaged broken shortage issue somossa shomossa noshto vanga bhanga "
          "সমস্যা ক্ষতিগ্রস্ত নষ্ট সংকট ভাঙা")

def _tokens(text):
    return re.findall(r"[a-z0-9\u0980-\u09FF]+", _norm(text))

def _match(token, keywords):
    """Length of the longest keyword matching this word, or 0."""
    best = 0
    for k in _norm(keywords).split():
        if k.isascii():
            hit = token in (k, k + "s")      # whole words: 'broad' is not 'road'
        else:
            hit = token.startswith(k)        # allows suffixes: রাস্তার, পানির
        if hit:
            best = max(best, len(k))
    return best

def classify_complaint(description):
    scores = dict.fromkeys(CATEGORIES, 0)
    for token in _tokens(description):
        length, category = max((_match(token, words), name) for name, words in CATEGORIES.items())
        if length:
            scores[category] += 1
    best = max(scores, key=scores.get)       # ties go to the category listed first
    return best if scores[best] else "General"

def assess_priority(description):
    tokens = _tokens(description)
    for level, words in (("High", HIGH), ("Medium", MEDIUM)):
        if any(_match(t, words) for t in tokens):
            return level
    return "Low"
