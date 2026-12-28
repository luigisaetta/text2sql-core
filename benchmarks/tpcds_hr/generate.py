"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Generate the rows of the 14 HR tables (dicts by column name), the same for a seed.

The structure, the people, the assignments, the salaries, the reviews and the positions
come from the simulation; the payroll, the absences, the training enrollments and the
applications are derived here from the employment periods, with the same random generator.
"""

from __future__ import annotations

import datetime as dt
import math

from . import reference as ref
from .simulation import (
    SEED,
    Person,
    Simulation,
    add_working_days,
    date_key,
    month_end,
    months,
    poisson,
    working_days,
)

# Monthly weights of the start of the annual leave and of the sickness (Jan..Dec).
LEAVE_MONTHS = [3, 3, 5, 6, 6, 9, 14, 14, 6, 5, 4, 10]
SICK_MONTHS = [14, 13, 10, 7, 6, 5, 5, 5, 7, 9, 10, 13]
BONUS_FACTOR = {1: 0.0, 2: 0.5, 3: 1.0, 4: 1.3, 5: 1.6}


def yes_no(flag: bool) -> str:
    """Return Y or N.

    Args:
        flag: The boolean.

    Returns:
        "Y" if true, else "N".
    """
    return "Y" if flag else "N"


def generate(seed: int = SEED) -> dict[str, list[dict]]:
    """Simulate the period and build the rows of the 14 HR tables.

    Args:
        seed: The seed of the random generator: the same seed gives the same rows.

    Returns:
        Table name -> rows, each row a dict by column name.
    """
    sim = Simulation(seed)
    sim.run()
    return build_rows(sim)


def build_rows(sim: Simulation) -> dict[str, list[dict]]:
    """Build the rows of every table from a finished simulation.

    Args:
        sim: The simulation, after run().

    Returns:
        Table name -> rows.
    """
    rows = {
        "ORG_UNITS": unit_rows(sim),
        "PAY_GRADES": grade_rows(),
        "JOB_ROLES": role_rows(sim),
        "STAFF_MEMBERS": staff_rows(sim),
        "STAFF_ASSIGNMENTS": assignment_rows(sim),
        "SALARY_CHANGES": salary_rows(sim),
        "MONTHLY_PAYROLL": payroll_rows(sim),
        "ABSENCE_TYPES": absence_type_rows(),
        "ABSENCES": absence_rows(sim),
        "PERFORMANCE_REVIEWS": review_rows(sim),
        "TRAINING_COURSES": course_rows(),
        "COURSE_ENROLLMENTS": enrollment_rows(sim),
    }
    rows["OPEN_POSITIONS"], rows["CANDIDATE_APPLICATIONS"] = position_rows(sim)
    return rows


def site_columns(site: tuple[str, int] | None) -> dict:
    """Return the three site keys of an assignment or a position.

    Args:
        site: (kind, TPC-DS key) of a site team, or None.

    Returns:
        SHOP_KEY, DEPOT_KEY and CONTACT_CENTER_KEY, at most one of them set.
    """
    kind, key = site if site else (None, None)
    return {
        "SHOP_KEY": key if kind == "shop" else None,
        "DEPOT_KEY": key if kind == "depot" else None,
        "CONTACT_CENTER_KEY": key if kind == "center" else None,
    }


def unit_rows(sim: Simulation) -> list[dict]:
    """Return the ORG_UNITS rows.

    Args:
        sim: The finished simulation.

    Returns:
        One row per unit.
    """
    return [
        {
            "UNIT_KEY": unit.key,
            "UNIT_CODE": f"OU{unit.key:03d}",
            "UNIT_NAME": unit.name,
            "PARENT_UNIT_KEY": unit.parent,
            "UNIT_LEVEL": unit.level,
            "FUNCTION_AREA": unit.area,
            "COST_CENTER_CODE": f"CC{4000 + unit.key * 10}",
            "CREATED_DATE": unit.created,
            "CLOSED_DATE": unit.closed,
        }
        for unit in sim.units
    ]


def grade_rows() -> list[dict]:
    """Return the PAY_GRADES rows.

    Returns:
        One row per grade.
    """
    return [
        {
            "GRADE_KEY": n,
            "GRADE_CODE": code,
            "MIN_ANNUAL_SALARY": float(minimum),
            "MAX_ANNUAL_SALARY": round(minimum * ref.GRADE_WIDTH, 2),
            "BONUS_TARGET_PERCENTAGE": float(bonus),
        }
        for n, (code, minimum, bonus) in enumerate(ref.GRADES, start=1)
    ]


def role_rows(sim: Simulation) -> list[dict]:
    """Return the JOB_ROLES rows.

    Args:
        sim: The finished simulation (role keys).

    Returns:
        One row per role.
    """
    grade_keys = {code: n for n, (code, *_rest) in enumerate(ref.GRADES, start=1)}
    return [
        {
            "ROLE_KEY": sim.roles[title],
            "ROLE_CODE": f"R{sim.roles[title]:03d}",
            "ROLE_TITLE": title,
            "JOB_FAMILY": family,
            "GRADE_KEY": grade_keys[grade],
            "IS_MANAGERIAL": yes_no(managerial),
            "IS_HOURLY": yes_no(hourly),
        }
        for title, family, grade, managerial, hourly in ref.ROLES
    ]


def staff_rows(sim: Simulation) -> list[dict]:
    """Return the STAFF_MEMBERS rows, with the line manager on the last day of work.

    Args:
        sim: The finished simulation.

    Returns:
        One row per person ever employed.
    """
    rows = []
    for person in sim.people:
        part_time = person.fte < 1
        rows.append(
            {
                "STAFF_KEY": person.key,
                "STAFF_CODE": f"E{100000 + person.key}",
                "FIRST_NAME": person.first_name,
                "LAST_NAME": person.last_name,
                "GENDER": person.gender,
                "BIRTH_DATE": person.birth,
                "HIRE_DATE": person.hire,
                "TERMINATION_DATE": person.end,
                "TERMINATION_REASON": person.end_reason,
                "CONTRACT_TYPE": person.contract,
                "WORK_PATTERN": "Part-time" if part_time else "Full-time",
                "FTE": person.fte,
                "LINE_MANAGER_KEY": sim.manager_of(person, person.last_day()),
                "HOME_STATE": person.home_state,
            }
        )
    return rows


def assignment_rows(sim: Simulation) -> list[dict]:
    """Return the STAFF_ASSIGNMENTS rows: one per tenure, by person and start.

    Args:
        sim: The finished simulation.

    Returns:
        The assignments with their validity period.
    """
    rows = []
    for person in sim.people:
        for tenure in person.tenures:
            rows.append(
                {
                    "ASSIGNMENT_KEY": len(rows) + 1,
                    "STAFF_KEY": person.key,
                    "UNIT_KEY": tenure.slot.unit.key,
                    "ROLE_KEY": sim.roles[tenure.slot.role],
                    **site_columns(tenure.slot.unit.site),
                    "VALID_FROM": tenure.start,
                    "VALID_TO": tenure.end,
                    "ASSIGNMENT_REASON": tenure.reason,
                }
            )
    return rows


def salary_rows(sim: Simulation) -> list[dict]:
    """Return the SALARY_CHANGES rows.

    Args:
        sim: The finished simulation.

    Returns:
        One row per change of the annual base salary, in USD.
    """
    rows = []
    for person in sim.people:
        for effective, amount, reason in person.salaries:
            rows.append(
                {
                    "CHANGE_KEY": len(rows) + 1,
                    "STAFF_KEY": person.key,
                    "EFFECTIVE_DATE": effective,
                    "ANNUAL_BASE_SALARY": float(amount),
                    "CHANGE_REASON": reason,
                    "CURRENCY_CODE": "USD",
                }
            )
    return rows


def overtime_hours(sim: Simulation, kind: str | None, month: int) -> float:
    """Draw the overtime hours of an hourly person in a month.

    Args:
        sim: The simulation (random generator).
        kind: shop, depot, center or None (office).
        month: The month: the shops work more in November and December.

    Returns:
        Hours, 0 or more.
    """
    mean = {"shop": 6, "depot": 8, "center": 5}.get(kind or "", 2)
    if kind == "shop" and month in (11, 12):
        mean = 15 if month == 11 else 20
    return max(0.0, round(sim.rng.gauss(mean, mean / 2), 1))


def payroll_rows(sim: Simulation) -> list[dict]:
    """Return the MONTHLY_PAYROLL rows: one per person and month worked.

    Base pay is the salary of the month end (or the last day of work), by FTE and days
    worked; the hourly roles have overtime; the March payroll has the bonus of the year
    before, by rating and grade target.

    Args:
        sim: The finished simulation.

    Returns:
        The payroll rows, keyed by PAY_DATE_KEY (the last day of the month).
    """
    rows = []
    for person in sim.people:
        for year, month in months():
            first, last = dt.date(year, month, 1), month_end(year, month)
            start, stop = max(first, person.hire), min(last, person.last_day())
            if start > stop:
                continue
            rows.append(pay_row(sim, person, year, month, start, stop, len(rows) + 1))
    return rows


def pay_row(sim: Simulation, person: Person, year, month, start, stop, key) -> dict:
    """Return the payroll row of a person for one month.

    Args:
        sim: The simulation.
        person: The member of staff.
        year: The year.
        month: The month.
        start: The first day worked in the month.
        stop: The last day worked in the month.
        key: The PAYROLL_KEY.

    Returns:
        The row.
    """
    last = month_end(year, month)
    salary = person.salary_on(stop)
    tenure = person.tenure_on(stop)
    role = tenure.slot.role
    hourly = sim.role_info[role][3]
    share = ((stop - start).days + 1) / last.day
    base = salary / 12 * person.fte * share
    hours = 0.0
    if hourly:
        kind = tenure.slot.unit.site[0] if tenure.slot.unit.site else None
        hours = round(overtime_hours(sim, kind, month) * share, 1)
    overtime = hours * salary / 2080 * 1.5
    bonus = 0.0
    rating = person.ratings.get(year - 1)
    if month == 3 and rating and stop == last:
        _minimum, _maximum, target = sim.grade(role)
        bonus = salary * target / 100 * BONUS_FACTOR[rating]
    gross = base + overtime + bonus
    tax = gross * (0.15 + 0.13 * min(1.0, salary / 150_000))
    benefits = base * 0.045 if person.contract == "Permanent" else 0.0
    values = [round(v, 2) for v in (base, overtime, bonus, gross, tax, benefits)]
    base, overtime, bonus, gross, tax, benefits = values
    return {
        "PAYROLL_KEY": key,
        "STAFF_KEY": person.key,
        "PAY_DATE_KEY": date_key(last),
        "BASE_PAY": base,
        "OVERTIME_HOURS": hours,
        "OVERTIME_PAY": overtime,
        "BONUS_PAY": bonus,
        "GROSS_PAY": gross,
        "TAX_WITHHELD": tax,
        "BENEFITS_DEDUCTION": benefits,
        "NET_PAY": round(gross - tax - benefits, 2),
    }


def absence_type_rows() -> list[dict]:
    """Return the ABSENCE_TYPES rows.

    Returns:
        One row per type.
    """
    return [
        {
            "ABSENCE_TYPE_KEY": n,
            "TYPE_CODE": code,
            "TYPE_NAME": name,
            "IS_PAID": yes_no(paid),
            "IS_SICKNESS": yes_no(sickness),
        }
        for n, (code, name, paid, sickness) in enumerate(ref.ABSENCE_TYPES, start=1)
    ]


def employed_span(person: Person, year: int) -> tuple[dt.date, dt.date] | None:
    """Return the part of a year in which a person was employed.

    Args:
        person: The member of staff.
        year: The year.

    Returns:
        The first and last day, or None if not employed that year.
    """
    start = max(dt.date(year, 1, 1), person.hire)
    stop = min(dt.date(year, 12, 31), person.last_day())
    return (start, stop) if start <= stop else None


def random_day(sim: Simulation, span: tuple[dt.date, dt.date], weights: list[int]) -> dt.date:
    """Draw a day of a span, the month chosen with weights.

    Args:
        sim: The simulation (random generator).
        span: The first and last possible day.
        weights: One weight per month, January first.

    Returns:
        A day of the span.
    """
    start, stop = span
    days = [start + dt.timedelta(n) for n in range((stop - start).days + 1)]
    return sim.rng.choices(days, [weights[day.month - 1] for day in days])[0]


class AbsencePlanner:
    """Place the absences of one person without overlaps, inside the employment."""

    def __init__(self, sim: Simulation, person: Person, rows: list[dict]):
        """Start the plan of a person.

        Args:
            sim: The simulation.
            person: The member of staff.
            rows: The ABSENCES rows, extended by add().
        """
        self.sim, self.person, self.rows = sim, person, rows
        self.taken: list[tuple[dt.date, dt.date]] = []
        self.types = {code: n for n, (code, *_r) in enumerate(ref.ABSENCE_TYPES, start=1)}

    def add(self, code: str, span, days: int, weights: list[int], approved: float) -> None:
        """Add one absence if it fits, up to three tries.

        Args:
            code: The absence type code.
            span: The employed part of the year.
            days: The working days requested.
            weights: The monthly weights of the start.
            approved: The probability that a request is approved.
        """
        rng = self.sim.rng
        for _ in range(3):
            start = add_working_days(random_day(self.sim, span, weights), 1)
            end = min(add_working_days(start, days), self.person.last_day(), ref.END)
            if start > end or any(start <= b and a <= end for a, b in self.taken):
                continue
            self.taken.append((start, end))
            status = "Approved"
            if code in ("VAC", "UNP", "STU"):
                status = rng.choices(["Approved", "Rejected", "Cancelled"], [approved, 0.05, 0.03])[
                    0
                ]
            approver = self.sim.manager_of(self.person, start)
            self.rows.append(
                {
                    "ABSENCE_KEY": len(self.rows) + 1,
                    "STAFF_KEY": self.person.key,
                    "ABSENCE_TYPE_KEY": self.types[code],
                    "START_DATE": start,
                    "END_DATE": end,
                    "WORKING_DAYS": float(working_days(start, end)),
                    "STATUS": status,
                    "APPROVED_BY_KEY": approver if status == "Approved" else None,
                }
            )
            return


def absence_rows(sim: Simulation) -> list[dict]:
    """Return the ABSENCES rows: leave, sickness and the rarer types, per person and year.

    Args:
        sim: The finished simulation.

    Returns:
        The absences, never overlapping for one person.
    """
    rows: list[dict] = []
    rng = sim.rng
    flat = [1] * 12
    for person in sim.people:
        planner = AbsencePlanner(sim, person, rows)
        for year in range(ref.START.year, ref.END.year + 1):
            span = employed_span(person, year)
            if span is None:
                continue
            share = ((span[1] - span[0]).days + 1) / 365
            if person.contract != "Seasonal":
                entitled = 20 * share * rng.uniform(0.7, 1.0)
                used = 0
                while used + 1 <= entitled:
                    days = min(rng.randint(1, 10), max(1, round(entitled - used)))
                    planner.add("VAC", span, days, LEAVE_MONTHS, 0.92)
                    used += days
            for _ in range(poisson(rng, 1.4 * share)):
                planner.add("SICK", span, rng.randint(1, 5), SICK_MONTHS, 1)
            age = (span[0] - person.birth).days / 365
            rare = [
                ("LTS", 0.015, (15, 60)),
                ("PAR", 0.012 if 24 <= age <= 42 else 0.0, (40, 90)),
                ("BER", 0.015, (3, 3)),
                ("UNP", 0.01, (2, 10)),
                ("STU", 0.02, (1, 5)),
                ("JUR", 0.007, (2, 10)),
            ]
            for code, probability, (low, high) in rare:
                if rng.random() < probability * share:
                    planner.add(code, span, rng.randint(low, high), flat, 0.9)
    return rows


def review_rows(sim: Simulation) -> list[dict]:
    """Return the PERFORMANCE_REVIEWS rows, written in January or February.

    Args:
        sim: The finished simulation.

    Returns:
        One row per person and reviewed year.
    """
    rows = []
    for person in sim.people:
        for year, rating in sorted(person.ratings.items()):
            day = dt.date(year, 12, 31)
            age = (day - person.birth).days / 365
            potential = "Medium"
            if rating >= 4 and age < 45 and sim.rng.random() < 0.6:
                potential = "High"
            elif rating <= 2 or age > 58:
                potential = "Low"
            written = dt.date(year + 1, 1, 10) + dt.timedelta(days=sim.rng.randint(0, 45))
            rows.append(
                {
                    "REVIEW_KEY": len(rows) + 1,
                    "STAFF_KEY": person.key,
                    "REVIEWER_KEY": sim.manager_of(person, day),
                    "REVIEW_YEAR": year,
                    "RATING": rating,
                    "POTENTIAL": potential,
                    "REVIEW_DATE": written,
                }
            )
    return rows


def course_rows() -> list[dict]:
    """Return the TRAINING_COURSES rows.

    Returns:
        One row per course.
    """
    return [
        {
            "COURSE_KEY": n,
            "COURSE_CODE": f"TC{n:03d}",
            "COURSE_TITLE": title,
            "CATEGORY": category,
            "DURATION_HOURS": float(hours),
            "COST_PER_PARTICIPANT": float(cost),
            "IS_MANDATORY": yes_no(mandatory),
        }
        for n, (title, category, hours, cost, mandatory) in enumerate(ref.COURSES, start=1)
    ]


# The optional courses by site kind (None: the office).
OPTIONAL_CATEGORIES = {
    "shop": ["Sales", "Customer care", "Systems", "Personal development"],
    "depot": ["Safety", "Systems", "Personal development"],
    "center": ["Customer care", "Systems", "Personal development"],
    None: ["Systems", "Personal development", "Leadership"],
}


def enrollment_rows(sim: Simulation) -> list[dict]:
    """Return the COURSE_ENROLLMENTS rows: mandatory courses, then optional ones.

    Args:
        sim: The finished simulation.

    Returns:
        The enrollments, each starting during the employment.
    """
    rows: list[dict] = []
    courses = {title: n for n, (title, *_r) in enumerate(ref.COURSES, start=1)}
    by_category: dict[str, list[str]] = {}
    for title, category, *_rest in ref.COURSES:
        by_category.setdefault(category, []).append(title)
    for person in sim.people:
        for title, start in planned_courses(sim, person, by_category):
            rows.append(enrollment(sim, person, courses[title], start, len(rows) + 1))
    return rows


def planned_courses(sim: Simulation, person: Person, by_category) -> list[tuple[str, dt.date]]:
    """Return the courses of a person with their start days.

    Args:
        sim: The simulation.
        person: The member of staff.
        by_category: Course titles by category.

    Returns:
        (course title, start day) pairs, all inside the employment and the period.
    """
    rng = sim.rng
    plan = []
    if person.hire >= ref.START:
        plan.append(("Company Induction", person.hire + dt.timedelta(days=rng.randint(0, 14))))
    for tenure in person.tenures:
        managerial = sim.role_info[tenure.slot.role][2]
        if tenure.start >= ref.START and tenure.reason == "Promotion" and managerial:
            start = tenure.start + dt.timedelta(days=rng.randint(10, 90))
            plan.append((rng.choice(ref.LEADERSHIP_COURSES), start))
        if tenure.slot.role == "Forklift Driver":
            start = max(tenure.start, ref.START) + dt.timedelta(days=rng.randint(0, 30))
            plan.append(("Forklift Operator Certification", start))
    for year in range(ref.START.year, ref.END.year + 1):
        span = employed_span(person, year)
        if span is None or person.contract == "Seasonal":
            continue
        tenure = person.tenure_on(span[1])
        kind = tenure.slot.unit.site[0] if tenure.slot.unit.site else None
        mandatory = list(ref.YEARLY_COMPLIANCE)
        if kind in ref.SITE_SAFETY:
            mandatory.append(ref.SITE_SAFETY[kind])
        for title in mandatory:
            plan.append((title, random_day(sim, span, [1] * 12)))
        share = ((span[1] - span[0]).days + 1) / 365
        for _ in range(poisson(rng, 0.7 * share)):
            category = rng.choice(OPTIONAL_CATEGORIES[kind])
            plan.append((rng.choice(by_category[category]), random_day(sim, span, [1] * 12)))
    last = min(person.last_day(), ref.END)
    return [(title, start) for title, start in plan if start <= last]


def enrollment(sim: Simulation, person: Person, course: int, start: dt.date, key: int) -> dict:
    """Return one enrollment with its outcome.

    Args:
        sim: The simulation.
        person: The member of staff.
        course: The COURSE_KEY.
        start: The start day.
        key: The ENROLLMENT_KEY.

    Returns:
        The row: In progress if it ends after the period, else Passed, Failed or
        Withdrawn (no completion date nor score when withdrawn).
    """
    rng = sim.rng
    hours = ref.COURSES[course - 1][2]
    completed = add_working_days(start, max(1, math.ceil(hours / 7)))
    if completed > ref.END:
        outcome = "In progress"
    else:
        outcome = rng.choices(["Passed", "Failed", "Withdrawn"], [0.86, 0.05, 0.09])[0]
    score = None
    if outcome == "Passed":
        score = rng.randint(60, 100)
    elif outcome == "Failed":
        score = rng.randint(20, 59)
    done = outcome in ("Passed", "Failed")
    return {
        "ENROLLMENT_KEY": key,
        "COURSE_KEY": course,
        "STAFF_KEY": person.key,
        "START_DATE_KEY": date_key(start),
        "COMPLETION_DATE": completed if done else None,
        "OUTCOME": outcome,
        "SCORE": score,
    }


def position_rows(sim: Simulation) -> tuple[list[dict], list[dict]]:
    """Return the OPEN_POSITIONS and CANDIDATE_APPLICATIONS rows.

    Args:
        sim: The finished simulation.

    Returns:
        The positions opened in the period and their applications.
    """
    positions, applications = [], []
    for position in sim.positions:
        if position.opened > ref.END:
            continue
        slot = position.slot
        positions.append(
            {
                "POSITION_KEY": position.key,
                "POSITION_CODE": f"P{position.opened.year}-{position.key:05d}",
                "ROLE_KEY": sim.roles[slot.role],
                "UNIT_KEY": slot.unit.key,
                **site_columns(slot.unit.site),
                "OPENED_DATE": position.opened,
                "CLOSED_DATE": position.closed,
                "STATUS": position.status,
                "FILLED_BY_KEY": position.filled_by,
            }
        )
        applications += position_applications(sim, position, len(applications))
    return positions, applications


def position_applications(sim: Simulation, position, offset: int) -> list[dict]:
    """Return the applications of one position.

    Args:
        sim: The simulation.
        position: The position.
        offset: The number of applications already written (for the keys).

    Returns:
        The applications: the hired one (internal or external), the other internal
        candidates, the external ones rejected or withdrawn; still in process for an
        open position.
    """
    rng = sim.rng
    seasonal = position.slot.seasonal
    managerial = sim.role_info[position.slot.role][2]
    count = rng.randint(2, 6) if seasonal else rng.randint(8, 30 if managerial else 18)
    last_day = min(position.closed or ref.END, ref.END)
    window = max(1, (last_day - position.opened).days - 3)
    rows = []

    def add(source, stage, outcome, staff=None):
        """Append one application.

        Args:
            source: The source channel.
            stage: The last stage reached.
            outcome: The outcome.
            staff: The STAFF_KEY of an internal or hired candidate.
        """
        applied = position.opened + dt.timedelta(days=rng.randint(0, window))
        rows.append(
            {
                "APPLICATION_KEY": offset + len(rows) + 1,
                "POSITION_KEY": position.key,
                "CANDIDATE_CODE": f"C{offset + len(rows) + 1:07d}",
                "SOURCE_CHANNEL": source,
                "APPLIED_DATE": min(applied, last_day),
                "STAGE_REACHED": stage,
                "OUTCOME": outcome,
                "STAFF_KEY": staff,
            }
        )

    channels = ["Job board", "Referral", "Agency", "Career site"]
    weights = [0.45, 0.15, 0.1, 0.3]
    if position.filled_by:
        internal = sim.people[position.filled_by - 1].hire < position.fill_day
        source = "Internal" if internal else rng.choices(channels, weights)[0]
        add(source, "Hired", "Hired", position.filled_by)
    for staff in position.internal:
        add("Internal", "Interview", "Rejected", staff)
    for _ in range(count):
        source = rng.choices(channels, weights)[0]
        if position.status == "Open":
            add(source, rng.choice(["Screening", "Interview"]), "In process")
            continue
        stage = rng.choices(["Screening", "Interview", "Offer"], [0.6, 0.32, 0.08])[0]
        outcome = rng.choices(["Rejected", "Withdrawn"], [0.85, 0.15])[0]
        if stage == "Offer":
            outcome = "Offer declined"
        add(source, stage, outcome)
    return rows
