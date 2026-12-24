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