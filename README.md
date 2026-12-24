# CivicLens

**Intelligent Public Service Intelligence, Complaint Analytics and Administrative Decision Support Platform**

## About the Project

CivicLens is an intelligent civic service platform designed to help citizens submit and track public service complaints while supporting authorities in identifying, analyzing, and managing administrative problems.

The platform aims to improve transparency, accountability, and data-driven decision-making in public service management.

## Problem Statement

Citizens often face difficulties when reporting public service problems and tracking their complaints. At the same time, authorities may struggle to identify recurring issues, prioritize urgent complaints, and analyze service-related problems across different locations.

CivicLens aims to address these challenges through a centralized complaint management and administrative decision support platform.

## Key Features

- Citizen Registration and Login
- Citizen Complaint Submission
- Evidence Attachment
- Automatic Complaint Classification
- Location-Based Complaint Analysis
- Duplicate Complaint Detection
- Priority Assessment
- Complaint Tracking
- Citizen Dashboard
- Administrative Dashboard
- Complaint Status Management
- Audit Trail and Activity Logging
- Administrative Analytics

## AI/NLP Capabilities

CivicLens uses a rule-based Natural Language Processing (NLP) approach to analyze complaint descriptions.

- Keyword-based complaint classification
- Bangla and English keyword recognition
- Automatic priority assessment (High, Medium, Low)
- Basic duplicate complaint identification

**Note:** The current prototype uses rule-based techniques rather than a trained machine learning model.

## Technology Stack

| Component | Technology |
|---|---|
| Frontend | HTML, CSS, JavaScript |
| Backend | Python (Flask) |
| Database | SQLite |
| AI/NLP | Python (Rule-Based NLP) |
| Mapping | Leaflet.js, GeoJSON |

## Project Structure

```text
CivicLens/
│
├── app.py
├── requirements.txt
│
├── ai/
│   └── classifier.py
│
├── database/
│   └── civiclens.db
│
├── static/
│   ├── css/
│   │   └── style.css
│   ├── js/
│   │   └── script.js
│   └── uploads/
│
└── templates/
    ├── index.html
    ├── submit_complaint.html
    ├── admin_dashboard.html
    ├── track_complaint.html
    ├── login.html
    ├── citizen_register.html
    ├── citizen_login.html
    ├── citizen_dashboard.html
    ├── my_complaints.html
    └── audit_logs.html
```

## Installation and Setup

### Prerequisites

- Python 3.10 or later
- Git
- Web Browser

### 1. Clone the Repository

```bash
git clone https://github.com/Babu-Marma/CivicLens.git
cd CivicLens
```

### 2. Create a Virtual Environment

```bash
python -m venv venv
```

### 3. Activate the Virtual Environment

**Windows:**

```bash
venv\Scripts\activate
```

**Linux/macOS:**

```bash
source venv/bin/activate
```

### 4. Install Dependencies

```bash
pip install -r requirements.txt
```

### 5. Run the Application

```bash
python app.py
```

### 6. Open in Browser

Visit the following address:

```text
http://127.0.0.1:5000
```

## Project Information

- **Project Name:** CivicLens
- **Competition:** YSSE INNOVATION 1.0 – Inter-Wing Hackathon Competition 2026
- **Track:** GovTech
- **Category:** Civic Technology

## Privacy and Security

CivicLens incorporates privacy-conscious complaint tracking and role-based access concepts.

- Citizens can access their own complaint records.
- Public complaint tracking avoids exposing personal information.
- Administrative activities are recorded through audit logs.

The current version is a prototype and requires further security testing before production deployment.

## Current Development Status

CivicLens is currently a working prototype developed for the YSSE INNOVATION 1.0 – Inter-Wing Hackathon Competition 2026.

Some intelligent features use rule-based approaches and may require further improvement, validation, and testing.

## Limitations

- Rule-based classification may not understand every Bangla, English, or Banglish expression.
- Duplicate detection may not identify all similar complaints.
- Priority assessment depends on predefined keywords.
- Further testing is needed to improve accuracy, fairness, and reliability.

## Future Improvements

- Advanced Bangla and Banglish NLP support
- Machine Learning-based complaint classification
- Improved semantic duplicate detection
- Enhanced geographical visualization
- Advanced administrative analytics
- Stronger privacy and security mechanisms
- Improved reporting and decision support

## Team

Developed by the **CivicLens Team** for YSSE INNOVATION 1.0 – Inter-Wing Hackathon Competition 2026.

**GitHub Repository:**  
https://github.com/Babu-Marma/CivicLens

---

*Building a more transparent, accountable, and intelligent public service system.*
