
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
