"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: The fixed HR data: org units, pay grades, job roles, staffing, absence types, courses.

Everything here is invented: no real organization, person or salary. The work sites are
the TPC-DS shops, depots and contact centers (business names), by key: only the shop
versions with sales (1, 2, 4, 7, 8, 10) and one version per contact center (1, 2, 4).
"""

from __future__ import annotations

import datetime as dt

START = dt.date(1998, 1, 1)
END = dt.date(2002, 12, 31)

# TPC-DS key -> name (SHOPS.SHOP_NAME, CONTACT_CENTERS.NAME; depots by number).
SHOPS = {1: "ought", 2: "able", 4: "ese", 7: "ation", 8: "eing", 10: "bar"}
DEPOTS = {1: "1", 2: "2", 3: "3", 4: "4", 5: "5"}
CONTACT_CENTERS = {1: "NY Metro", 2: "Mid Atlantic", 4: "North Midwest"}

# The Catalog Order Processing department closes on this date: its staff move to the
# contact center teams (assignment reason Restructuring).
CLOSED_UNIT = "Catalog Order Processing"
CLOSURE_DATE = dt.date(2001, 6, 30)

# Pay grades: code, minimum annual salary (USD), bonus target in percent of the salary.
GRADES = [
    ("G01", 18_500, 0),
    ("G02", 22_000, 0),
    ("G03", 26_000, 2),
    ("G04", 31_000, 3),
    ("G05", 37_500, 5),
    ("G06", 45_000, 6),
    ("G07", 54_000, 8),
    ("G08", 65_000, 10),
    ("G09", 78_000, 12),
    ("G10", 94_000, 15),
    ("G11", 115_000, 20),
    ("G12", 160_000, 25),
]
GRADE_WIDTH = 1.45  # the maximum salary of a grade is its minimum times this

# Job roles: title, job family, grade, managerial, hourly.
ROLES = [
    ("Sales Associate", "Retail", "G01", False, True),
    ("Cashier", "Retail", "G01", False, True),
    ("Stock Clerk", "Retail", "G01", False, True),
    ("Senior Sales Associate", "Retail", "G02", False, True),
    ("Department Supervisor", "Retail", "G04", True, True),
    ("Assistant Shop Manager", "Retail", "G06", True, False),
    ("Shop Manager", "Retail", "G08", True, False),
    ("Warehouse Operative", "Logistics", "G01", False, True),
    ("Forklift Driver", "Logistics", "G02", False, True),
    ("Shift Leader", "Logistics", "G04", True, True),
    ("Depot Manager", "Logistics", "G08", True, False),
    ("Customer Service Agent", "Customer Service", "G02", False, True),
    ("Senior Agent", "Customer Service", "G03", False, True),
    ("Team Leader", "Customer Service", "G05", True, False),
    ("Contact Center Manager", "Customer Service", "G08", True, False),
    ("Order Processing Clerk", "Customer Service", "G02", False, True),
    ("Administrative Assistant", "Administration", "G02", False, True),
    ("Payroll Officer", "Finance", "G04", False, False),
    ("Accountant", "Finance", "G06", False, False),
    ("Analyst", "Finance", "G05", False, False),
    ("Senior Analyst", "Finance", "G07", False, False),
    ("Recruiter", "People", "G05", False, False),
    ("Trainer", "People", "G05", False, False),
    ("Compensation Specialist", "People", "G05", False, False),
    ("IT Support Technician", "Technology", "G04", False, False),
    ("Software Engineer", "Technology", "G07", False, False),
    ("Senior Software Engineer", "Technology", "G09", False, False),
    ("Marketing Coordinator", "Marketing", "G04", False, False),
    ("Merchandiser", "Merchandising", "G05", False, False),
    ("Buyer", "Merchandising", "G06", False, False),
    ("Planner", "Merchandising", "G05", False, False),
    ("Department Manager", "Management", "G09", True, False),
    ("Division Director", "Management", "G11", True, False),
    ("Chief Executive", "Management", "G12", True, False),
]

# The role that manages a unit, by unit level: its holder is the line manager of the
# unit staff. Site teams (level 4) have their own manager role (SITE_TEAMS).
MANAGER_ROLE = {1: "Chief Executive", 2: "Division Director", 3: "Department Manager"}

# Who can be promoted to a role: the holders of these roles, in the same unit or in its
# child units. A vacancy of another role is always filled from outside.
FEEDERS = {
    "Senior Sales Associate": ["Sales Associate", "Cashier"],
    "Department Supervisor": ["Senior Sales Associate"],
    "Assistant Shop Manager": ["Department Supervisor"],
    "Shop Manager": ["Assistant Shop Manager"],
    "Forklift Driver": ["Warehouse Operative"],
    "Shift Leader": ["Forklift Driver"],
    "Depot Manager": ["Shift Leader"],
    "Senior Agent": ["Customer Service Agent"],
    "Team Leader": ["Senior Agent"],
    "Contact Center Manager": ["Team Leader"],
    "Senior Analyst": ["Analyst"],
    "Senior Software Engineer": ["Software Engineer"],
    "Department Manager": [
        "Senior Analyst",
        "Senior Software Engineer",
        "Accountant",
        "Buyer",
        "Shop Manager",
        "Depot Manager",
        "Contact Center Manager",
    ],
    "Division Director": ["Department Manager"],
}

# The site teams (level 4): kind, parent department, manager role, staffing (role, slots).
SITE_TEAMS = {
    "shop": (
        "Shop Network",
        "Shop Manager",
        [
            ("Shop Manager", 1),
            ("Assistant Shop Manager", 2),
            ("Department Supervisor", 8),
            ("Senior Sales Associate", 20),
            ("Sales Associate", 70),
            ("Cashier", 25),
            ("Stock Clerk", 14),
        ],
    ),
    "depot": (
        "Distribution Network",
        "Depot Manager",
        [
            ("Depot Manager", 1),
            ("Shift Leader", 4),
            ("Forklift Driver", 10),
            ("Warehouse Operative", 25),
        ],
    ),
    "center": (
        "Contact Center Network",
        "Contact Center Manager",
        [
            ("Contact Center Manager", 1),
            ("Team Leader", 6),
            ("Senior Agent", 10),
            ("Customer Service Agent", 43),
        ],
    ),
}

# Divisions (level 2) and their departments (level 3) with their staffing besides the
# Department Manager. The Head Office (level 1) has the Chief Executive and an assistant.
DIVISIONS = {
    "Retail Operations": {
        "Shop Network": [("Administrative Assistant", 1)],
        "Visual Merchandising": [("Merchandiser", 6)],
    },
    "Catalog Operations": {
        "Catalog Planning": [("Planner", 4), ("Buyer", 4)],
        "Catalog Order Processing": [("Order Processing Clerk", 10)],
    },
    "Online Operations": {
        "Web Merchandising": [("Merchandiser", 4), ("Analyst", 2)],
        "Web Platform": [("Software Engineer", 5), ("Senior Software Engineer", 2)],
    },
    "Logistics": {
        "Distribution Network": [("Administrative Assistant", 1)],
        "Transport Planning": [("Planner", 5)],
    },
    "Customer Service": {
        "Contact Center Network": [("Administrative Assistant", 1)],
        "Service Quality": [("Analyst", 3), ("Trainer", 2)],
    },
    "Finance": {
        "Accounting": [("Accountant", 6), ("Administrative Assistant", 1)],
        "Financial Planning": [("Analyst", 3), ("Senior Analyst", 2)],
        "Payroll Services": [("Payroll Officer", 4)],
    },
    "People": {
        "Talent Acquisition": [("Recruiter", 5)],
        "Learning and Development": [("Trainer", 4)],
        "Compensation and Benefits": [("Compensation Specialist", 3), ("Senior Analyst", 1)],
    },
    "Technology": {
        "IT Operations": [("IT Support Technician", 6)],
        "Software Development": [("Software Engineer", 6), ("Senior Software Engineer", 3)],
    },
    "Marketing": {
        "Campaign Management": [("Marketing Coordinator", 4), ("Analyst", 2)],
        "Market Research": [("Analyst", 3), ("Senior Analyst", 1)],
    },
}
HEAD_OFFICE = [("Chief Executive", 1), ("Administrative Assistant", 1)]

# New slots opened each January from 1999: the online business grows.
GROWTH = {"Web Platform": "Software Engineer", "Web Merchandising": "Merchandiser"}

# Absence types: code, name, paid, sickness.
ABSENCE_TYPES = [
    ("VAC", "Annual leave", True, False),
    ("SICK", "Sickness", True, True),
    ("LTS", "Long-term sickness", True, True),
    ("PAR", "Parental leave", True, False),
    ("BER", "Bereavement leave", True, False),
    ("UNP", "Unpaid leave", False, False),
    ("STU", "Study leave", True, False),
    ("JUR", "Jury service", True, False),
]

# Training courses: title, category, hours, cost per participant (USD), mandatory.
COURSES = [
    ("Company Induction", "Compliance", 7, 0, True),
    ("Data Protection Essentials", "Compliance", 2, 40, True),
    ("Anti-Bribery and Ethics", "Compliance", 2, 40, True),
    ("Fire Safety Awareness", "Safety", 3, 55, True),
    ("Manual Handling", "Safety", 3, 60, True),
    ("Forklift Operator Certification", "Safety", 16, 420, True),
    ("First Aid at Work", "Safety", 18, 310, False),
    ("Warehouse Safety Refresher", "Safety", 4, 80, False),
    ("Point of Sale Basics", "Systems", 4, 60, False),
    ("Inventory System Essentials", "Systems", 6, 95, False),
    ("Spreadsheet Skills", "Systems", 8, 150, False),
    ("Advanced Spreadsheet Modelling", "Systems", 14, 380, False),
    ("Database Querying", "Systems", 14, 450, False),
    ("Web Analytics", "Systems", 10, 390, False),
    ("Selling Skills", "Sales", 8, 140, False),
    ("Upselling and Cross-selling", "Sales", 6, 120, False),
    ("Visual Merchandising Principles", "Sales", 10, 260, False),
    ("Loss Prevention", "Sales", 4, 70, False),
    ("Handling Difficult Customers", "Customer care", 6, 130, False),
    ("Telephone Etiquette", "Customer care", 4, 70, False),
    ("Complaint Resolution", "Customer care", 6, 140, False),
    ("Service Excellence", "Customer care", 8, 210, False),
    ("First-time Manager", "Leadership", 21, 950, False),
    ("Coaching for Performance", "Leadership", 12, 640, False),
    ("Leading Change", "Leadership", 14, 820, False),
    ("Strategic Thinking", "Leadership", 16, 1_250, False),
    ("Budgeting for Managers", "Leadership", 8, 430, False),
    ("Interviewing Skills", "Leadership", 6, 280, False),
    ("Time Management", "Personal development", 4, 95, False),
    ("Presentation Skills", "Personal development", 8, 260, False),
    ("Negotiation Skills", "Personal development", 12, 560, False),
    ("Business Writing", "Personal development", 6, 180, False),
]
# The mandatory courses: Induction for every hire, then once a year (Compliance) or for
# the site roles (Safety, Forklift for the forklift drivers).
YEARLY_COMPLIANCE = ["Data Protection Essentials", "Anti-Bribery and Ethics"]
SITE_SAFETY = {"shop": "Fire Safety Awareness", "depot": "Manual Handling"}
LEADERSHIP_COURSES = ["First-time Manager", "Coaching for Performance", "Leading Change"]

# Invented people: first and last names drawn at random from these words.
FIRST_NAMES = {
    "F": (
        "Abigail Alice Amanda Angela Anna Barbara Brenda Carmen Carol Catherine Cynthia "
        "Deborah Denise Diana Donna Elena Emily Emma Grace Hannah Helen Irene Jacqueline "
        "Janet Jennifer Jessica Joan Julia Karen Kathleen Laura Linda Lisa Lucia Margaret "
        "Maria Megan Melissa Michelle Monica Nancy Nicole Olivia Pamela Patricia Rachel "
        "Rebecca Rosa Ruth Sandra Sarah Sharon Sophia Stephanie Susan Teresa Valerie "
        "Victoria Virginia Wendy"
    ),
    "M": (
        "Aaron Adam Albert Alan Andrew Anthony Arthur Benjamin Brian Bruce Carl Charles "
        "Christopher Daniel David Dennis Douglas Edward Eric Frank Gary George Gregory "
        "Harold Henry Jack James Jason Jeffrey Jerry John Jonathan Joseph Joshua Keith "
        "Kenneth Kevin Larry Lawrence Luis Marco Mark Matthew Michael Nathan Patrick Paul "
        "Peter Philip Raymond Richard Robert Roger Ronald Samuel Scott Steven Thomas "
        "Timothy Walter"
    ),
}
LAST_NAMES = (
    "Adams Alvarez Anderson Bailey Baker Barnes Bell Bennett Brooks Brown Bryant Butler "
    "Campbell Carter Castillo Clark Coleman Collins Cook Cooper Cox Cruz Davis Diaz "
    "Edwards Evans Fisher Flores Ford Foster Garcia Gibson Gomez Gonzalez Gordon Graham "
    "Gray Green Griffin Hall Hamilton Harris Hayes Henderson Hernandez Hill Holmes Howard "
    "Hughes Jackson James Jenkins Johnson Jones Jordan Kelly Kennedy King Lee Lewis Long "
    "Lopez Marshall Martin Martinez Mason Mendoza Miller Mitchell Moore Morales Morgan "
    "Morris Murphy Murray Myers Nelson Nguyen Ortiz Owens Parker Patterson Perez Perry "
    "Peterson Phillips Powell Price Ramirez Reed Reyes Reynolds Richardson Rivera Roberts "
    "Robinson Rodriguez Rogers Ross Russell Sanchez Sanders Scott Simmons Smith Stewart "
    "Sullivan Taylor Thomas Thompson Torres Turner Walker Wallace Ward Washington Watson "
    "West White Williams Wilson Wood Wright Young"
)
# Most of the staff live in Tennessee, where the sites are; some in the nearby states.
HOME_STATES = [("TN", 0.82), ("KY", 0.06), ("AL", 0.04), ("GA", 0.03), ("MS", 0.03), ("AR", 0.02)]
