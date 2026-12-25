# CivicLens

**Intelligent Public Service Intelligence, Complaint Analytics and Administrative Decision Support Platform**

## About the Project

CivicLens is an intelligent civic service platform designed to help citizens submit and track public service complaints while supporting authorities in identifying, analyzing, prioritizing, and managing administrative problems.

The platform aims to improve transparency, accountability, and data-driven decision-making in public service management.

## Problem Statement

Citizens often face difficulties when reporting public service problems and tracking their complaints. Authorities may also struggle to identify recurring issues, prioritize urgent complaints, assign responsibilities, and monitor unresolved complaints.

CivicLens addresses these challenges through a centralized complaint management and administrative decision support platform.

## Key Features

### 1. Citizen Management
- Citizen Registration and Login
- Citizen Dashboard
- Personal Complaint History
- Secure Access to Individual Complaint Records

### 2. Complaint Management
- Citizen Complaint Submission
- Evidence Attachment
- Automatic Complaint Classification
- Priority Assessment
- Duplicate Complaint Detection
- Complaint Tracking
- Complaint Status Management

### 3. Emergency Complaint Detection
- Identification of urgent public safety complaints using predefined keywords.
- High-priority identification for emergency-related complaints.
- Emergency indicators for administrative attention.

### 4. Administrative Dashboard
- Centralized Complaint Management
- Complaint Statistics and Analytics
- Priority-Based Complaint Overview
- Complaint Status Updates
- Administrative Activity Monitoring

### 5. Task Assignment and Responsibility Management
- Assignment of complaints to responsible officers.
- Officer task management.
- Task status updates.
- Deadline-based task monitoring.
- Task reassignment by administrators.

### 6. Accountability and Escalation
- Monitoring of pending and overdue complaints.
- Deadline-based complaint monitoring.
- Identification of long-pending complaints.
- Escalation workflow for delayed complaints.
- Tracking of administrative actions and escalation history.

### 7. Audit Trail and Activity Logging
- Recording administrative activities.
- Monitoring complaint status changes.
- Maintaining an activity history for accountability.

### 8. Location-Based Complaint Analysis
- Location-based complaint statistics.
- Geographical analysis of reported public service problems.

## AI/NLP Capabilities

CivicLens uses a rule-based Natural Language Processing (NLP) approach to analyze complaint descriptions.

- Keyword-based complaint classification.
- Bangla and English keyword recognition.
- Automatic priority assessment (High, Medium, Low).
- Basic duplicate complaint identification.
- Identification of predefined emergency-related keywords.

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
├── README.md
│
├── ai/
│   └── classifier.py
│
├── database/
│
├── static/
│   ├── css/
│   │   └── style.css
│   ├── js/
│   │   └── script.js
│   ├── images/
│   │   └── logo files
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
    ├── audit_logs.html
    └── officer-related templates
```

*Note: The project structure should be synchronized with the actual files in the repository.*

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

Visit:

```text
http://127.0.0.1:5000
```

## Project Information

- **Project Name:** CivicLens
- **Project Title:** Intelligent Public Service Intelligence, Complaint Analytics and Administrative Decision Support Platform
- **Competition:** YSSE INNOVATION 1.0 – Inter-Wing Hackathon Competition 2026
- **Track:** GovTech
- **Category:** Civic Technology

## Privacy and Security

CivicLens incorporates privacy-conscious complaint tracking and role-based access concepts.

- Citizens can access their own complaint records.
- Public complaint tracking avoids exposing personal information.
- Administrative activities are recorded through audit logs.
- Role-based access is used to separate user responsibilities.

The current version is a prototype and requires further security testing before production deployment.

## Current Development Status

CivicLens is a working prototype developed for YSSE INNOVATION 1.0 – Inter-Wing Hackathon Competition 2026.

It provides a centralized platform for complaint submission, tracking, classification, administrative management, and accountability-oriented workflows.

## Limitations

- Rule-based classification may not understand every Bangla, English, or Banglish expression.
- Duplicate detection may not identify all semantically similar complaints.
- Priority and emergency assessment depend on predefined keywords.
- Administrative escalation is a software workflow and does not automatically enforce real-world government action.
- Further testing is required before production deployment.

## Future Improvements

- Advanced Bangla and Banglish NLP support.
- Machine Learning-based complaint classification.
- Improved semantic duplicate detection.
- Enhanced geographical visualization.
- Advanced administrative analytics.
- Stronger privacy and security mechanisms.
- Real-world government service integration.

## Team

Developed by the **CivicLens Team** for YSSE INNOVATION 1.0 – Inter-Wing Hackathon Competition 2026.

**GitHub Repository:**  
https://github.com/Babu-Marma/CivicLens

---

*Building a more transparent, accountable, and intelligent public service system.*
