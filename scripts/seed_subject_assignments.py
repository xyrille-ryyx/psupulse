"""Seed curriculum-based student subjects, faculty demo accounts, faculty subjects,
and subject-aligned synthetic feedback.

Usage:  python scripts/seed_subject_assignments.py

This script:
1. Creates 5 faculty demo accounts (faculty01..faculty05) if they don't exist.
2. Assigns curriculum subjects to students student01..student45 per year/semester groups:
   - student01-10: Year 1, Semester 1
   - student11-20: Year 2, Semester 1
   - student21-30: Year 3, Semester 1
   - student31-45: Year 4, Semester 1
3. Assigns 2-3 actual curriculum subjects to each faculty member.
4. Generates 8-15 subject-aligned synthetic feedback comments per subject,
   balanced across positive/neutral/negative, marked is_synthetic=True.

Preserves existing accounts and feedback records. Safe to re-run.
"""

import os
import random
from datetime import date, timedelta

import _bootstrap  # noqa: F401

from app import create_app
from app.extensions import db
from app.models import (
    Curriculum, Feedback, FeedbackWindow, SentimentResult, StudentSubject,
    FacultySubject, User,
)
from app.utils.privacy import scrub_pii

# ---------------------------------------------------------------------------
# Faculty demo accounts (username, full_name, password)
# ---------------------------------------------------------------------------
FACULTY_DEMO = [
    ("faculty01", "Prof. Maria Dela Cruz", "faculty12345"),
    ("faculty02", "Prof. John Reyes", "faculty12345"),
    ("faculty03", "Prof. Ana Santos", "faculty12345"),
    ("faculty04", "Prof. Roberto Lim", "faculty12345"),
    ("faculty05", "Prof. Liza Gomez", "faculty12345"),
]

# Faculty -> (year_level, semester, [subject_codes])
# Each faculty teaches 2-3 actual curriculum subjects.
FACULTY_ASSIGNMENTS = [
    ("faculty01", 1, 1, ["URD_CC101_IT", "URD_CC102_IT"]),
    ("faculty02", 2, 1, ["URD_OOP101_IT", "URD_CC104_IT", "URD_HCI101_IT"]),
    ("faculty03", 3, 1, ["URD_IM102_IT", "URD_MD101_IT"]),
    ("faculty04", 4, 1, ["URD_SIA101_IT", "URD_IAS102_IT", "URD_CAP102_IT"]),
    ("faculty05", 3, 2, ["URD_IAS101_IT", "URD_IPT101_IT"]),
]

# Student -> year_level, semester groups
STUDENT_GROUPS = {
    "1": range(1, 11),   # student01-10: Year 1, Semester 1
    "2": range(11, 21),  # student11-20: Year 2, Semester 1
    "3": range(21, 31),  # student21-30: Year 3, Semester 1
    "4": range(31, 46),  # student31-45: Year 4, Semester 1
}

# ---------------------------------------------------------------------------
# Subject-aligned synthetic feedback templates
# ---------------------------------------------------------------------------
SYNTHETIC_FEEDBACK = {
    # Programming subjects
    "URD_CC102_IT": {  # Fundamentals of Programming
        "positive": [
            "The discussion about variables and control structures helped me understand programming basics.",
            "Madali lang intindihin yung introduction to programming, ang examples are clear.",
            "I enjoyed writing my first Python program and seeing it run.",
            "The coding exercises were engaging and reinforced the lesson well.",
            "Natuto ako ng malalim about algorithms through the practical activities.",
        ],
        "neutral": [
            "Some programming concepts are understandable but I need more practice with loops.",
            "The lectures are okay but the pacing sometimes feels fast.",
            "Okay naman yung activities pero medyo challenging yung debugging part.",
            "I understand the basics but still struggle with writing functions from scratch.",
        ],
        "negative": [
            "The programming activity was difficult because the instructions were not detailed enough.",
            "I had trouble understanding how to use functions and parameters correctly.",
            "Kulang sa hands-on exercises for beginners like me.",
            "The quiz covered topics we never discussed in class.",
        ],
    },
    "URD_CC101_IT": {  # Introduction to Computing
        "positive": [
            "The overview of computing concepts was very informative and well-organized.",
            "I learned a lot about how computers work from the inside out.",
            "The history of computing discussion was interesting and engaging.",
            "Good introduction to the field of information technology.",
        ],
        "neutral": [
            "Some topics are basic but I still need to review the hardware components.",
            "The lecture was okay but could use more visual aids.",
            "I understand the concepts but need more time to absorb everything.",
        ],
        "negative": [
            "The course moved too fast through the fundamentals of computing.",
            "I had trouble understanding binary number systems and data representation.",
        ],
    },
    "URD_CC103_IT": {  # Intermediate Programming
        "positive": [
            "Object-oriented programming concepts are now clearer after this week's lesson.",
            "The inheritance and polymorphism examples were very helpful.",
            "I enjoyed implementing classes and objects in my projects.",
        ],
        "neutral": [
            "Some intermediate topics are understandable but require more practice.",
            "The pacing was okay but I need to review encapsulation more.",
        ],
        "negative": [
            "I struggled with understanding multiple inheritance and its use cases.",
            "The programming exercises were too advanced for the level of instruction given.",
        ],
    },
    "URD_OOP101_IT": {  # Object Oriented Programming
        "positive": [
            "The encapsulation and abstraction concepts helped me design better classes.",
            "I liked the hands-on OOP activities that simulated real-world scenarios.",
            "Polymorphism discussion was engaging with good code examples.",
        ],
        "neutral": [
            "OOP principles are understandable but abstract without more examples.",
            "The class design activities were okay but took longer than expected.",
        ],
        "negative": [
            "I had trouble understanding how inheritance works in complex class hierarchies.",
            "The OOP project instructions were vague and confusing.",
        ],
    },
    # Database subjects
    "URD_CC105_IT": {  # Information Management 1 (Fundamentals of Database)
        "positive": [
            "The SQL query exercises helped me understand database retrieval.",
            "Database normalization concepts were explained clearly with examples.",
            "I enjoyed designing ER diagrams for the case study.",
        ],
        "neutral": [
            "SQL joins are understandable but I need more practice with complex queries.",
            "The database design activity was okay but time-consuming.",
        ],
        "negative": [
            "I had trouble writing JOIN statements for multiple tables.",
            "The normalization rules were confusing and not well-explained.",
        ],
    },
    "URD_IM102_IT": {  # Information Management 2 (Advance Database System)
        "positive": [
            "Advanced SQL queries and stored procedures were very useful.",
            "The database indexing discussion improved my understanding of performance.",
        ],
        "neutral": [
            "Some advanced topics are difficult without prior database experience.",
            "The transaction management concept was okay but abstract.",
        ],
        "negative": [
            "I struggled with understanding database normalization beyond 3NF.",
            "The advanced database assignment lacked clear step-by-step guidance.",
        ],
    },
    # Networking subjects
    "URD_NET101_IT": {  # Networking 1 (Fundamentals of Networking)
        "positive": [
            "The OSI model discussion helped me understand how networks communicate.",
            "I liked the hands-on network configuration activity.",
            "IP addressing and subnetting were explained well.",
        ],
        "neutral": [
            "Network protocols are understandable but there are many to memorize.",
            "The packet tracing activity was okay but challenging.",
        ],
        "negative": [
            "I had trouble understanding how routers forward packets between networks.",
            "The subnetting exercise was too difficult without enough examples.",
        ],
    },
    "URD_NET102_IT": {  # Networking 2 (Advance Networking)
        "positive": [
            "Advanced routing protocols were interesting and relevant.",
            "The network security discussion added value to the course.",
        ],
        "neutral": [
            "Some advanced networking concepts require more lab time.",
            "The WAN technologies topic was okay but brief.",
        ],
        "negative": [
            "Configuring VLANs was difficult without proper equipment simulation.",
            "The advanced networking lab instructions were incomplete.",
        ],
    },
    # Systems/Integration subjects
    "URD_SIA101_IT": {  # System Integration and Architecture
        "positive": [
            "The discussion about API integration helped me understand how different applications communicate.",
            "The practical activity on connecting system components made the topic easier to understand.",
            "Maganda yung discussion about system interoperability, especially yung actual examples.",
        ],
        "neutral": [
            "The integration concepts are understandable, but I still need more practice with API implementation.",
            "Some topics about middleware were discussed quickly.",
            "Okay naman yung activities, pero medyo challenging yung integration exercises.",
        ],
        "negative": [
            "The API integration activity was difficult because the instructions were not detailed enough.",
            "I had trouble understanding how the different system components communicate.",
            "Kulang pa sa hands-on exercises about system integration.",
        ],
    },
    "URD_SAD101_IT": {  # System Analysis and Design
        "positive": [
            "The system analysis techniques were practical and applicable.",
            "I enjoyed creating DFDs and ER diagrams for the system design project.",
            "Requirements gathering discussion was insightful and well-structured.",
        ],
        "neutral": [
            "System design patterns are understandable but need more case studies.",
            "The SDLC phases were okay but some were rushed.",
        ],
        "negative": [
            "I had trouble translating requirements into a proper system design.",
            "The UML diagram exercise was confusing without enough examples.",
        ],
    },
    "URD_IPT101_IT": {  # Integrative Programming and Technologies
        "positive": [
            "Integrating different technologies into one system was a great capstone experience.",
            "The middleware discussion showed how disparate systems can work together.",
        ],
        "neutral": [
            "Integration patterns are understandable but complex to implement.",
            "The project scope was ambitious for the time given.",
        ],
        "negative": [
            "I struggled to connect the frontend and backend components properly.",
            "The integrative programming assignment lacked clear integration guidelines.",
        ],
    },
    # Web development subjects
    "URD_WD101_IT": {  # Web Development
        "positive": [
            "HTML and CSS fundamentals were taught clearly with good examples.",
            "I enjoyed building my first static website from scratch.",
            "JavaScript basics were introduced at the right pace.",
        ],
        "neutral": [
            "Responsive design concepts are understandable but need more practice.",
            "The web development activity was okay but took longer than expected.",
        ],
        "negative": [
            "I had trouble understanding CSS positioning and layout.",
            "The JavaScript assignment was too advanced for beginners.",
        ],
    },
    "URD_WS101_IT": {  # Web Systems and Technologies 1
        "positive": [
            "Client-server architecture was explained with relevant examples.",
            "I liked learning about how web applications work end-to-end.",
        ],
        "neutral": [
            "Web technologies are broad and some topics felt superficial.",
            "The HTTP protocol discussion was okay but technical.",
        ],
        "negative": [
            "Understanding REST APIs was difficult without prior web development experience.",
            "The web systems project instructions were vague.",
        ],
    },
    # Mobile development
    "URD_MD101_IT": {  # Mobile Application Development 1
        "positive": [
            "Mobile UI design principles were practical and engaging.",
            "I enjoyed building a simple mobile app interface.",
        ],
        "neutral": [
            "Mobile development concepts are new and require more hands-on time.",
            "The emulator setup was okay but slow.",
        ],
        "negative": [
            "I had trouble understanding mobile app lifecycle and state management.",
            "The mobile app project was difficult without enough device testing.",
        ],
    },
    # HCI subjects
    "URD_HCI101_IT": {  # Human Computer Interaction 1
        "positive": [
            "Usability principles helped me design better user interfaces.",
            "The user-centered design discussion was insightful.",
        ],
        "neutral": [
            "HCI theories are understandable but abstract without real users.",
            "The heuristic evaluation activity was okay but time-consuming.",
        ],
        "negative": [
            "I struggled with applying usability heuristics to actual designs.",
            "The HCI project requirements were not clearly communicated.",
        ],
    },
    # Capstone subjects
    "URD_CAP101_IT": {  # Capstone Project 1
        "positive": [
            "The project proposal process was well-guided by the instructor.",
            "I appreciated the regular consultation hours for our capstone.",
        ],
        "neutral": [
            "Capstone planning is understandable but overwhelming in scope.",
            "The literature review requirement was okay but extensive.",
        ],
        "negative": [
            "Finding a feasible capstone project idea was difficult.",
            "The project timeline was too tight for the deliverables required.",
        ],
    },
    "URD_CAP102_IT": {  # Capstone Project 2
        "positive": [
            "Implementing our capstone system was rewarding and educational.",
            "The final defense preparation was helpful and thorough.",
        ],
        "neutral": [
            "System integration in the capstone was challenging but manageable.",
            "Testing and debugging took longer than anticipated.",
        ],
        "negative": [
            "Integrating all modules into one working system was very difficult.",
            "The capstone documentation requirements were excessive.",
        ],
    },
    # IAS subjects
    "URD_IAS101_IT": {  # Information Assurance and Security 1
        "positive": [
            "Cybersecurity fundamentals were relevant and eye-opening.",
            "The access control discussion was practical and applicable.",
        ],
        "neutral": [
            "Security policies are understandable but dense with terminology.",
            "The risk assessment activity was okay but brief.",
        ],
        "negative": [
            "I had trouble understanding cryptographic concepts and their applications.",
            "The security lab setup was difficult without proper tools.",
        ],
    },
    "URD_IAS102_IT": {  # Information Assurance and Security 2
        "positive": [
            "Advanced security protocols were interesting and timely.",
            "The penetration testing discussion added practical value.",
        ],
        "neutral": [
            "Some advanced topics require prior security knowledge.",
            "The incident response concept was okay but theoretical.",
        ],
        "negative": [
            "I struggled with understanding security auditing and compliance.",
            "The advanced security assignment lacked step-by-step guidance.",
        ],
    },
    # OS subjects
    "URD_OS101_IT": {  # Operating System Application
        "positive": [
            "Process management and scheduling were explained clearly.",
            "I enjoyed the hands-on OS installation and configuration activity.",
        ],
        "neutral": [
            "Memory management concepts are understandable but abstract.",
            "The OS lab activity was okay but required more time.",
        ],
        "negative": [
            "I had trouble understanding virtual memory and paging.",
            "The operating system assignment was difficult without enough examples.",
        ],
    },
    # SA subjects
    "URD_SA101_IT": {  # System Administration and Maintenance
        "positive": [
            "Linux administration commands were practical and useful.",
            "The server configuration discussion was relevant.",
        ],
        "neutral": [
            "System administration concepts are broad and require more practice.",
            "The user management activity was okay but basic.",
        ],
        "negative": [
            "I struggled with understanding shell scripting and automation.",
            "The system administration lab was difficult without root access.",
        ],
    },
    # SP subjects
    "URD_SP101_IT": {  # Social and Professional Issues
        "positive": [
            "The ethics in IT discussion was thought-provoking and relevant.",
            "I appreciated the case studies on professional responsibility.",
        ],
        "neutral": [
            "Social issues in computing are understandable but broad.",
            "The professional ethics topic was okay but subjective.",
        ],
        "negative": [
            "I had trouble connecting ethical theories to real IT scenarios.",
            "The social and professional issues essay was vaguely defined.",
        ],
    },
    # CC subjects
    "URD_CC104_IT": {  # Data Structures and Algorithms
        "positive": [
            "Data structures like arrays and linked lists were explained well.",
            "Algorithm analysis with Big O notation was insightful.",
        ],
        "neutral": [
            "Some algorithms are understandable but hard to implement from scratch.",
            "The sorting algorithm discussion was okay but fast-paced.",
        ],
        "negative": [
            "I struggled with implementing recursive algorithms correctly.",
            "The data structures project was too complex for the time given.",
        ],
    },
    "URD_CC106_IT": {  # Application Development and Emerging Technologies
        "positive": [
            "Emerging technologies discussion was forward-looking and relevant.",
            "I enjoyed learning about new application development frameworks.",
        ],
        "neutral": [
            "Some emerging tech topics are too new to have stable best practices.",
            "The application development overview was okay but broad.",
        ],
        "negative": [
            "I had trouble understanding how to evaluate emerging technologies critically.",
            "The emerging tech project lacked clear evaluation criteria.",
        ],
    },
    # MS subjects
    "URD_MS101_IT": {  # Discrete Mathematics
        "positive": [
            "Set theory and logic foundations were clearly explained.",
            "The discrete math examples were practical and easy to follow.",
        ],
        "neutral": [
            "Proof techniques are understandable but require more practice.",
            "The combinatorics topic was okay but abstract.",
        ],
        "negative": [
            "I struggled with understanding mathematical induction proofs.",
            "The discrete mathematics assignment was difficult without enough examples.",
        ],
    },
    "URD_MS102_IT": {  # Quantitative Methods
        "positive": [
            "Statistical methods were useful for data-driven decisions.",
            "The probability discussion was relevant to IT applications.",
        ],
        "neutral": [
            "Quantitative techniques are understandable but calculation-heavy.",
            "The statistical analysis activity was okay but time-consuming.",
        ],
        "negative": [
            "I had trouble understanding regression analysis and its assumptions.",
            "The quantitative methods project was difficult without statistical software.",
        ],
    },
    # GE subjects (feedback eligible)
    "URD_GE5": {  # The Contemporary World
        "positive": [
            "The globalization discussion was relevant to current events.",
            "I appreciated the diverse perspectives presented in class.",
        ],
        "neutral": [
            "Contemporary issues are broad and some felt superficial.",
            "The social sciences approach was okay but unfamiliar.",
        ],
        "negative": [
            "I had trouble connecting globalization concepts to IT specifically.",
            "The contemporary world essay assignment was vaguely defined.",
        ],
    },
    "URD_GE6": {  # Science, Technology and Society
        "positive": [
            "The impact of technology on society was eye-opening.",
            "STS case studies were engaging and well-chosen.",
        ],
        "neutral": [
            "Science and technology ethics are understandable but complex.",
            "The STS discussion was okay but sometimes theoretical.",
        ],
        "negative": [
            "I struggled with evaluating technology's societal impact objectively.",
            "The STS project requirements were not clearly communicated.",
        ],
    },
    "URD_GE7": {  # Mathematics in the Modern World
        "positive": [
            "Mathematical patterns in nature were interesting and applicable.",
            "The problem-solving strategies were practical.",
        ],
        "neutral": [
            "Some math concepts are understandable but abstract without context.",
            "The modern math topic was okay but basic.",
        ],
        "negative": [
            "I had trouble applying mathematical modeling to real-world problems.",
            "The mathematics assignment was difficult without enough examples.",
        ],
    },
    "URD_GE4": {  # Purposive Communication
        "positive": [
            "Technical writing skills were practical for documentation.",
            "The public speaking activities helped build confidence.",
        ],
        "neutral": [
            "Communication theories are understandable but repetitive.",
            "The writing workshop was okay but needed more feedback.",
        ],
        "negative": [
            "I struggled with writing formal technical reports.",
            "The communication assignment rubric was unclear.",
        ],
    },
    "URD_GE1": {  # Understanding the Self
        "positive": [
            "Self-reflection activities were meaningful and personal.",
            "The psychology concepts were accessible and relevant.",
        ],
        "neutral": [
            "Understanding the self is broad and some topics felt superficial.",
            "The personal development discussion was okay but subjective.",
        ],
        "negative": [
            "I had trouble connecting self-concept to academic performance.",
            "The self-assessment exercise was vaguely defined.",
        ],
    },
    "URD_GE2": {  # Readings in Philippine History
        "positive": [
            "Philippine historical events were presented engagingly.",
            "The primary source analysis was insightful.",
        ],
        "neutral": [
            "Historical analysis is understandable but requires extensive reading.",
            "The Philippine history topic was okay but dense.",
        ],
        "negative": [
            "I struggled with memorizing dates and historical figures.",
            "The history assignment required more primary sources than provided.",
        ],
    },
    "URD_GE3": {  # Art Appreciation
        "positive": [
            "Art history overview was interesting and culturally enriching.",
            "The art critique activity was creative and fun.",
        ],
        "neutral": [
            "Art concepts are subjective and hard to standardize.",
            "The appreciation topic was okay but brief.",
        ],
        "negative": [
            "I had trouble understanding art movements and their contexts.",
            "The art project was difficult without artistic background.",
        ],
    },
    "URD_GE8": {  # The Life and Works of Rizal
        "positive": [
            "Rizal's life story was inspiring and well-presented.",
            "The novels discussion was relevant to Filipino identity.",
        ],
        "neutral": [
            "Rizal's works are important but some parts felt repetitive.",
            "The historical context was okay but extensive.",
        ],
        "negative": [
            "I struggled with analyzing Noli Me Tangere deeply.",
            "The Rizal essay assignment was vaguely defined.",
        ],
    },
    "URD_GE9": {  # Ethics
        "positive": [
            "Ethical theories were practical for IT decision-making.",
            "The case studies on computer ethics were engaging.",
        ],
        "neutral": [
            "Ethics in computing is understandable but situational.",
            "The moral philosophy topic was okay but abstract.",
        ],
        "negative": [
            "I had trouble applying ethical frameworks to IT dilemmas.",
            "The ethics case study was difficult without clear guidelines.",
        ],
    },
    "URD_GEE3": {  # Reading Visual Arts
        "positive": [
            "Visual arts analysis was creative and engaging.",
            "The visual literacy discussion was insightful.",
        ],
        "neutral": [
            "Visual arts concepts are subjective and interpretive.",
            "The art reading topic was okay but narrow.",
        ],
        "negative": [
            "I had trouble interpreting visual symbolism in artworks.",
            "The visual arts assignment required more art background.",
        ],
    },
    "URD_GEE4": {  # Global Citizenship
        "positive": [
            "Global citizenship concepts were relevant in an interconnected world.",
            "The cultural diversity discussion was enriching.",
        ],
        "neutral": [
            "Global issues are broad and complex to cover in one subject.",
            "The citizenship topic was okay but idealistic.",
        ],
        "negative": [
            "I struggled with understanding my role as a global citizen in IT.",
            "The global citizenship project was vaguely defined.",
        ],
    },
    "URD_GEEL1": {  # Living in the IT Era
        "positive": [
            "IT's impact on daily life was relevant and relatable.",
            "The digital literacy discussion was practical.",
        ],
        "neutral": [
            "IT era concepts are understandable but some were basic.",
            "The technology and society topic was okay but brief.",
        ],
        "negative": [
            "I had trouble critically evaluating technology's role in society.",
            "The IT era assignment was vaguely defined.",
        ],
    },
    "URD_GEEL2": {  # The Entrepreneurial Mind
        "positive": [
            "Entrepreneurship concepts were practical for IT startups.",
            "The business model discussion was insightful.",
        ],
        "neutral": [
            "Entrepreneurial thinking is understandable but hard to apply.",
            "The startup idea activity was okay but basic.",
        ],
        "negative": [
            "I struggled with creating a viable business plan.",
            "The entrepreneurship assignment lacked clear structure.",
        ],
    },
    # TECH subjects
    "URD_TECH101_IT": {  # Technopreneurship
        "positive": [
            "Technology entrepreneurship concepts were forward-looking.",
            "The startup pitch activity was engaging.",
        ],
        "neutral": [
            "Technopreneurship is understandable but requires business knowledge.",
            "The tech startup topic was okay but broad.",
        ],
        "negative": [
            "I had trouble developing a technology business model.",
            "The technopreneurship project was difficult without mentorship.",
        ],
    },
    # MT subjects
    "URD_MT101_IT": {  # Multimedia Technologies
        "positive": [
            "Multimedia design principles were practical and creative.",
            "I enjoyed working with digital media tools.",
        ],
        "neutral": [
            "Multimedia concepts are broad and require specialized software.",
            "The design activity was okay but time-consuming.",
        ],
        "negative": [
            "I struggled with video editing and multimedia integration.",
            "The multimedia project required resources not available to all.",
        ],
    },
    # CC106
    "URD_CC106_IT": {  # Application Development and Emerging Technologies
        "positive": [
            "Application development frameworks were modern and relevant.",
            "I enjoyed building a small application with new tools.",
        ],
        "neutral": [
            "Emerging technologies change too fast to standardize.",
            "The app development overview was okay but broad.",
        ],
        "negative": [
            "I had trouble choosing the right framework for our project.",
            "The emerging technologies assignment lacked clear criteria.",
        ],
    },
}

# DA track subjects
DA_SYNTHETIC_FEEDBACK = {
    "URD_DA_DW101": {  # Data Warehousing 1
        "positive": [
            "The data warehouse architecture discussion was clear and structured.",
            "I understood ETL processes better after this week's activity.",
        ],
        "neutral": [
            "Dimensional modeling is understandable but complex.",
            "The data warehousing concept was okay but theoretical.",
        ],
        "negative": [
            "I had trouble understanding star schema vs snowflake schema.",
            "The data warehousing assignment lacked clear examples.",
        ],
    },
    "URD_DA_DM101": {  # Data Mining 1
        "positive": [
            "Data mining techniques were practical for pattern discovery.",
            "The classification algorithm discussion was engaging.",
        ],
        "neutral": [
            "Clustering algorithms are understandable but need more practice.",
            "The data mining topic was okay but mathematical.",
        ],
        "negative": [
            "I struggled with understanding association rule mining.",
            "The data mining project was difficult without proper datasets.",
        ],
    },
}

# Merge DA subjects into main feedback dict
SYNTHETIC_FEEDBACK.update(DA_SYNTHETIC_FEEDBACK)


def main():
    app = create_app()
    with app.app_context():
        # -----------------------------------------------------------
        # 1. Create faculty demo accounts
        # -----------------------------------------------------------
        for username, full_name, password in FACULTY_DEMO:
            user = User.query.filter_by(username=username).first()
            if not user:
                user = User(username=username, full_name=full_name, role="faculty", active=True)
                user.set_password(password)
                db.session.add(user)
                db.session.flush()
                print(f"Created faculty account: {username} ({full_name})")
            else:
                print(f"Faculty account already exists: {username}")

        db.session.commit()

        # -----------------------------------------------------------
        # 2. Assign faculty subjects
        # -----------------------------------------------------------
        for username, year_level, semester, subject_codes in FACULTY_ASSIGNMENTS:
            user = User.query.filter_by(username=username).first()
            if not user:
                print(f"WARNING: Faculty {username} not found, skipping subject assignments.")
                continue
            for code in subject_codes:
                subj = Curriculum.query.filter_by(course_code=code).first()
                if not subj:
                    print(f"WARNING: Subject {code} not found in curriculum, skipping.")
                    continue
                existing = FacultySubject.query.filter_by(
                    faculty_id=user.id, subject_code=code,
                    year_level=year_level, semester=semester
                ).first()
                if not existing:
                    fs = FacultySubject(
                        faculty_id=user.id, subject_code=code,
                        year_level=year_level, semester=semester
                    )
                    db.session.add(fs)
                    print(f"  Assigned {code} ({subj.course_title}) to {username} (Y{year_level} S{semester})")
                else:
                    print(f"  Already assigned: {username} -> {code} Y{year_level} S{semester}")
        db.session.commit()

        # -----------------------------------------------------------
        # 3. Assign student subjects (student01-45)
        # -----------------------------------------------------------
        for year_str, num_range in STUDENT_GROUPS.items():
            year_level = int(year_str)
            semester = 1
            subjects = Curriculum.query.filter_by(
                year_level=year_level, semester=semester, feedback_eligible=True
            ).order_by(Curriculum.course_code).all()
            if not subjects:
                print(f"WARNING: No feedback-eligible subjects for Y{year_level} S{semester}")
                continue
            for n in num_range:
                username = f"student{n:02d}"
                user = User.query.filter_by(username=username).first()
                if not user:
                    print(f"  Student {username} not found, skipping.")
                    continue
                for subj in subjects:
                    existing = StudentSubject.query.filter_by(
                        student_id=user.id, subject_code=subj.course_code,
                        year_level=year_level, semester=semester
                    ).first()
                    if not existing:
                        ss = StudentSubject(
                            student_id=user.id, subject_code=subj.course_code,
                            year_level=year_level, semester=semester
                        )
                        db.session.add(ss)
        db.session.commit()
        print(f"Student subject assignments created for {sum(len(r) for r in STUDENT_GROUPS.values())} students.")

        # -----------------------------------------------------------
        # 4. Generate synthetic feedback per subject
        # -----------------------------------------------------------
        # Get an open window or use the most recent processed window
        window = (FeedbackWindow.query.filter_by(status="open")
                  .order_by(FeedbackWindow.start_date.desc()).first())
        if not window:
            window = (FeedbackWindow.query.order_by(FeedbackWindow.start_date.desc()).first())
        if not window:
            print("WARNING: No feedback windows found. Skipping synthetic feedback generation.")
            return

        print(f"Using feedback window: {window.label} (id={window.id})")

        total_generated = 0
        for subject_code, sentiment_groups in SYNTHETIC_FEEDBACK.items():
            subj = Curriculum.query.filter_by(course_code=subject_code).first()
            if not subj:
                print(f"  Skipping {subject_code}: not in curriculum")
                continue

            # Find students assigned to this subject for this term
            students = (
                db.session.query(User)
                .join(StudentSubject, StudentSubject.student_id == User.id)
                .filter(
                    StudentSubject.subject_code == subject_code,
                    StudentSubject.year_level == subj.year_level,
                    StudentSubject.semester == subj.semester,
                    User.role == "student",
                    User.active == True,
                )
                .all()
            )
            if not students:
                print(f"  Skipping {subject_code}: no assigned students for Y{subj.year_level} S{subj.semester}")
                continue

            # Determine total comments: 8-15, distributed across sentiments
            total_comments = random.randint(8, 15)
            sentiments = ["positive", "neutral", "negative"]
            per_sentiment = {
                s: max(1, total_comments // len(sentiments)) for s in sentiments
            }
            # Distribute remainder
            remainder = total_comments - sum(per_sentiment.values())
            for i in range(remainder):
                per_sentiment[sentiments[i % len(sentiments)]] += 1

            generated_for_subject = 0
            for sentiment in sentiments:
                templates = SYNTHETIC_FEEDBACK[subject_code].get(sentiment, [])
                if not templates:
                    continue
                count = min(per_sentiment[sentiment], len(students) * 3)  # cap per student
                for i in range(count):
                    text = random.choice(templates)
                    student = random.choice(students)
                    clean, redacted = scrub_pii(text)
                    today = date.today() - timedelta(days=random.randint(0, 6))
                    fb = Feedback(
                        window_id=window.id,
                        unit_id=None,
                        course_code=subject_code,
                        subject_id=subject_code,
                        year_level=subj.year_level,
                        semester=subj.semester,
                        text=clean,
                        pii_redacted=redacted,
                        submitted_on=today,
                        is_synthetic=True,
                    )
                    db.session.add(fb)
                    db.session.flush()  # get feedback.id
                    # Add sentiment result
                    score_map = {"positive": 0.6, "neutral": 0.0, "negative": -0.6}
                    score = score_map[sentiment] + random.uniform(-0.15, 0.15)
                    score = max(-1.0, min(1.0, round(score, 2)))
                    sr = SentimentResult(
                        feedback_id=fb.id,
                        label=sentiment,
                        score=score,
                        confidence=0.85,
                        positive_score=max(0, score),
                        negative_score=max(0, -score),
                        topic="instruction",
                        topics_json='{"instruction": 1}',
                        keywords_json='["discussion", "activity", "lesson"]',
                        analyzer_version="lexicon-rules-1.0",
                    )
                    db.session.add(sr)
                    generated_for_subject += 1
            total_generated += generated_for_subject
            print(f"  Generated {generated_for_subject} synthetic comments for {subject_code} ({subj.course_title})")

        db.session.commit()
        print(f"\nSeed complete: {total_generated} synthetic feedback comments generated.")


if __name__ == "__main__":
    main()
