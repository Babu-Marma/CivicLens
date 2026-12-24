
def classify_complaint(description):
    text = description.lower()

    categories = {
        "Water Supply": ["water", "পানি", "জল", "পানির"],
        "Electricity": ["electricity", "বিদ্যুৎ", "কারেন্ট", "লাইন"],
        "Road & Transport": ["road", "রাস্তা", "গর্ত", "যাতায়াত"],
        "Sanitation": ["garbage", "ময়লা", "আবর্জনা", "ড্রেন"],
        "Public Safety": ["theft", "চুরি", "নিরাপত্তা", "হয়রানি"],
        "Healthcare": ["hospital", "হাসপাতাল", "চিকিৎসা", "ডাক্তার"]
    }

    for category, keywords in categories.items():
        for keyword in keywords:
            if keyword in text:
                return category

    return "General"


# AI Priority Assessment
def assess_priority(description):
    text = description.lower()

    if detect_emergency(description):
        return "High"

    high_keywords = [
        "emergency", "urgent", "danger", "severe",
        "critical", "death", "accident", "fire",
        "জরুরি", "বিপদ", "মৃত্যু", "দুর্ঘটনা",
        "আগুন", "গুরুতর"
    ]

    medium_keywords = [
        "problem", "damage", "broken", "shortage",
        "issue", "সমস্যা", "ক্ষতিগ্রস্ত", "নষ্ট",
        "সংকট"
    ]

    for keyword in high_keywords:
        if keyword in text:
            return "High"

    for keyword in medium_keywords:
        if keyword in text:
            return "Medium"

    return "Low"


def detect_emergency(description):
    """Detect high-confidence public safety emergencies in English and Bangla."""
    text = (description or "").lower()
    wire_terms = ("wire", "electrical wire", "electric wire")
    wire_dangers = ("fell", "fallen", "hanging", "caught fire", "fire", "live", "sparking")
    if any(term in text for term in wire_terms) and any(danger in text for danger in wire_dangers):
        return True
    emergency_keywords = [
        "fallen electric wire", "fallen electrical wire",
        "live wire", "live electrical wire", "electric wire hanging",
        "wire caught fire", "electrical fire", "electrocution",
        "gas leak", "gas leakage", "explosion",
        "road collapse", "bridge collapse", "building collapse",
        "dangerous collapse", "major road damage",
        "live current", "people in danger",
        "বিদ্যুৎ তার কাটা", "বিদ্যুৎ লাইনে আগুন", "লাইভ ওয়্যার",
        "ঝুলন্ত বিদ্যুৎ", "ঝুলন্ত বিদ্যুত", "বিদ্যুতের লাইন",
        "গ্যাস লিক", "গ্যাসের লিক", "বিস্ফোরণ",
        "রাস্তা ধসে", "সড়ক ধসে", "পুল ধস", "বৃদ্ধ ভবন ধস",
        "জীবন ঝুঁকি", "জীবনহানি", "দুর্ঘটনা"
    ]

    return any(keyword in text for keyword in emergency_keywords)
