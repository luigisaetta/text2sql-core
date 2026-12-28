"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Simulate the staff of 1998-2002: hires, departures, promotions, salaries, reviews.

A month by month simulation of the staff of the work sites (TPC-DS shops, depots and
contact centers) and of the head office departments:
- every slot (unit, role, site) starts filled on 1998-01-01;
- each month some people leave; their slot becomes an open position, filled later by an
  internal promotion (from the feeder roles) or by an external hire, with applications;
- each November the shops hire seasonal staff until January; the online units grow each
  January; the Catalog Order Processing department closes in 2001 and its staff move to
  the contact centers;
- yearly reviews (rating 1-5) drive the April salary reviews and the March bonuses.
generate.py turns the result into the rows of the tables.
"""

from __future__ import annotations

import calendar
import datetime as dt
import math
import random
from dataclasses import dataclass, field

from . import reference as ref

SEED = 20261228
# CALENDAR.DATE_KEY is the Julian day number: 1998-01-01 is 2450815.
JULIAN_OFFSET = 1_721_425
SITE_KINDS = ("shop", "depot", "center")
SITE_KEYS = {"shop": ref.SHOPS, "depot": ref.DEPOTS, "center": ref.CONTACT_CENTERS}


def date_key(day: dt.date) -> int:
    """Return the CALENDAR.DATE_KEY of a day.

    Args:
        day: The day.

    Returns:
        Its Julian day number.
    """
    return day.toordinal() + JULIAN_OFFSET


def month_end(year: int, month: int) -> dt.date:
    """Return the last day of a month.

    Args:
        year: The year.
        month: The month, 1-12.

    Returns:
        The last day.
    """
    return dt.date(year, month, calendar.monthrange(year, month)[1])


def months() -> list[tuple[int, int]]:
    """Return the (year, month) pairs of the simulated period, in order.

    Returns:
        From January 1998 to December 2002.
    """
    return [(y, m) for y in range(ref.START.year, ref.END.year + 1) for m in range(1, 13)]


def working_days(start: dt.date, end: dt.date) -> int:
    """Count the weekdays from start to end, both included.

    Args:
        start: The first day.
        end: The last day.

    Returns:
        The number of Mondays to Fridays.
    """
    return sum(1 for n in range((end - start).days + 1) if (start + dt.timedelta(n)).weekday() < 5)


def add_working_days(start: dt.date, days: int) -> dt.date:
    """Return the last day of a span of working days that starts on a day.

    Args:
        start: The first day (moved to the next Monday if on a weekend).
        days: The number of working days, at least 1.

    Returns:
        The last working day of the span.
    """
    day = start
    while day.weekday() >= 5:
        day += dt.timedelta(1)
    counted = 1
    while counted < days:
        day += dt.timedelta(1)
        if day.weekday() < 5:
            counted += 1
    return day


@dataclass
class Unit:
    """An org unit: the head office, a division, a department or a site team."""

    key: int
    name: str
    level: int
    parent: int | None
    area: str
    created: dt.date
    manager_role: str
    site: tuple[str, int] | None = None
    closed: dt.date | None = None


@dataclass
class Tenure:
    """A period of one person in one slot: one row of STAFF_ASSIGNMENTS."""

    staff: int
    slot: Slot
    start: dt.date
    reason: str
    end: dt.date | None = None

    def covers(self, day: dt.date) -> bool:
        """Say whether the tenure includes a day.

        Args:
            day: The day.

        Returns:
            True if start <= day <= end (no end: still running).
        """
        return self.start <= day and (self.end is None or day <= self.end)


@dataclass
class Slot:
    """A place for one person: a role in a unit, at a site for the site teams."""

    unit: Unit
    role: str
    seasonal: bool = False
    tenures: list[Tenure] = field(default_factory=list)

    def holder(self, day: dt.date) -> int | None:
        """Return the staff key in the slot on a day.

        Args:
            day: The day.

        Returns:
            The staff key, or None if the slot is vacant.
        """
        for tenure in reversed(self.tenures):
            if tenure.covers(day):
                return tenure.staff
        return None


@dataclass
class Person:
    """A member of staff and the facts that the simulation needs about them."""

    key: int
    first_name: str
    last_name: str
    gender: str
    birth: dt.date
    hire: dt.date
    contract: str
    fte: float
    home_state: str
    talent: float
    end: dt.date | None = None
    end_reason: str | None = None
    planned_end: dt.date | None = None
    tenures: list[Tenure] = field(default_factory=list)
    salaries: list[tuple[dt.date, float, str]] = field(default_factory=list)
    ratings: dict[int, int] = field(default_factory=dict)

    def tenure_on(self, day: dt.date) -> Tenure | None:
        """Return the tenure of the person on a day.

        Args:
            day: The day.

        Returns:
            The tenure, or None if not employed that day.
        """
        for tenure in reversed(self.tenures):
            if tenure.covers(day):
                return tenure
        return None

    def salary_on(self, day: dt.date) -> float:
        """Return the annual base salary in effect on a day.

        Args:
            day: The day.

        Returns:
            The last salary effective on or before the day.
        """
        amount = self.salaries[0][1]
        for effective, value, _reason in self.salaries:
            if effective <= day:
                amount = value
        return amount

    def last_day(self) -> dt.date:
        """Return the last day of employment within the period.

        Returns:
            The termination date, or the end of the period.
        """
        return self.end or ref.END


@dataclass
class Position:
    """An open position: one vacancy of a slot, with its applications."""

    key: int
    slot: Slot
    opened: dt.date
    fill_day: dt.date
    status: str = "Open"
    closed: dt.date | None = None
    filled_by: int | None = None
    internal: list[int] = field(default_factory=list)


class Simulation:
    """The state of the simulated company and the rules that change it."""

    def __init__(self, seed: int = SEED):
        """Build the units, roles and slots, and staff every slot on 1998-01-01.

        Args:
            seed: The seed of the random generator: the same seed gives the same data.
        """
        self.rng = random.Random(seed)
        self.units: list[Unit] = []
        self.roles = {title: n for n, (title, *_rest) in enumerate(ref.ROLES, start=1)}
        self.role_info = {title: rest for title, *rest in ref.ROLES}
        self.slots: list[Slot] = []
        self.people: list[Person] = []
        self.positions: list[Position] = []
        self.pending: list[Position] = []
        self.build_units()
        # the manager slots never change after the start: the line managers come from them
        self.manager_slots: dict[int, list[Slot]] = {}
        for slot in self.slots:
            if slot.role == slot.unit.manager_role:
                self.manager_slots.setdefault(slot.unit.key, []).append(slot)
        for slot in list(self.slots):
            self.staff_initial(slot)

    # --- structure -----------------------------------------------------------------

    def add_unit(self, name, level, parent, area, manager_role, site=None) -> Unit:
        """Add an org unit.

        Args:
            name: The unit name.
            level: 1 head office, 2 division, 3 department, 4 site team.
            parent: The parent unit, None for the head office.
            area: The function area (the division name).
            manager_role: The role of the unit manager.
            site: For a site team: (kind, TPC-DS key).

        Returns:
            The new unit.
        """
        created = dt.date(1997, 3, 13) if site else dt.date(1990, 1, 1)
        parent_key = parent.key if parent else None
        unit = Unit(len(self.units) + 1, name, level, parent_key, area, created, manager_role, site)
        self.units.append(unit)
        return unit

    def add_slots(self, unit: Unit, staffing: list[tuple[str, int]]) -> None:
        """Add the slots of a unit.

        Args:
            unit: The unit.
            staffing: (role, number of slots) pairs.
        """
        for role, count in staffing:
            self.slots += [Slot(unit, role) for _ in range(count)]

    def build_units(self) -> None:
        """Build the org units and their slots, from reference.py."""
        head = self.add_unit("Head Office", 1, None, "Corporate", ref.MANAGER_ROLE[1])
        self.add_slots(head, ref.HEAD_OFFICE)
        for division_name, departments in ref.DIVISIONS.items():
            division = self.add_unit(division_name, 2, head, division_name, ref.MANAGER_ROLE[2])
            self.add_slots(division, [(ref.MANAGER_ROLE[2], 1)])
            for name, staffing in departments.items():
                department = self.add_unit(name, 3, division, division_name, ref.MANAGER_ROLE[3])
                self.add_slots(department, [(ref.MANAGER_ROLE[3], 1), *staffing])
        for kind in SITE_KINDS:
            parent_name, manager_role, staffing = ref.SITE_TEAMS[kind]
            parent = self.unit_named(parent_name)
            label = {"shop": "Shop team", "depot": "Depot team", "center": "Contact center team"}
            for site_key, site_name in SITE_KEYS[kind].items():
                name = f"{label[kind]} {site_name}"
                team = self.add_unit(name, 4, parent, parent.area, manager_role, (kind, site_key))
                self.add_slots(team, staffing)

    def unit_named(self, name: str) -> Unit:
        """Return the unit with a name.

        Args:
            name: The unit name.

        Returns:
            The unit.
        """
        return next(unit for unit in self.units if unit.name == name)

    def children(self, unit: Unit) -> list[Unit]:
        """Return the direct child units of a unit.

        Args:
            unit: The parent unit.

        Returns:
            The units whose parent is this unit.
        """
        return [child for child in self.units if child.parent == unit.key]

    # --- people --------------------------------------------------------------------

    def grade(self, role: str) -> tuple[float, float, float]:
        """Return the pay range of a role.

        Args:
            role: The role title.

        Returns:
            Minimum and maximum annual salary, bonus target percentage.
        """
        code = self.role_info[role][1]
        _code, minimum, bonus = next(item for item in ref.GRADES if item[0] == code)
        return float(minimum), minimum * ref.GRADE_WIDTH, float(bonus)

    def new_person(self, role: str, hire: dt.date, contract: str, site_kind: str | None):
        """Create a member of staff for a role.

        Args:
            role: The first role, which sets the age and the working pattern.
            hire: The hire date.
            contract: Permanent, Fixed-term or Seasonal.
            site_kind: shop, depot or center for a site team, else None.

        Returns:
            The new person (not yet in a slot).
        """
        rng = self.rng
        gender = "F" if rng.random() < 0.52 else "M"
        managerial = self.role_info[role][2]
        age = rng.randint(30, 52) if managerial else rng.randint(18, 34)
        birth = hire - dt.timedelta(days=age * 365 + rng.randint(0, 364))
        hourly = self.role_info[role][3]
        part_time_share = {"shop": 0.3, "center": 0.2}.get(site_kind or "", 0.05)
        fte = 1.0
        if hourly and contract != "Seasonal" and rng.random() < part_time_share:
            fte = rng.choice([0.5, 0.6, 0.75, 0.8])
        states, weights = zip(*ref.HOME_STATES, strict=True)
        person = Person(
            key=len(self.people) + 1,
            first_name=rng.choice(ref.FIRST_NAMES[gender].split()),
            last_name=rng.choice(ref.LAST_NAMES.split()),
            gender=gender,
            birth=birth,
            hire=hire,
            contract=contract,
            fte=fte,
            home_state=rng.choices(states, weights)[0],
            talent=rng.gauss(0, 1),
        )
        self.people.append(person)
        return person

    def starting_salary(self, role: str, talent: float) -> float:
        """Return the salary of a new person in a role.

        Args:
            role: The role title.
            talent: The hidden talent of the person (mean 0).

        Returns:
            An annual salary inside the grade range, higher with the talent.
        """
        minimum, maximum, _bonus = self.grade(role)
        share = min(0.9, max(0.02, 0.3 + 0.12 * talent + self.rng.uniform(-0.15, 0.15)))
        return round(minimum + share * (maximum - minimum), -1)

    def start_tenure(self, person: Person, slot: Slot, start: dt.date, reason: str) -> None:
        """Put a person in a slot from a day.

        Args:
            person: The member of staff.
            slot: The slot.
            start: The first day.
            reason: Hire, Promotion or Restructuring.
        """
        tenure = Tenure(person.key, slot, start, reason)
        slot.tenures.append(tenure)
        person.tenures.append(tenure)

    def staff_initial(self, slot: Slot) -> None:
        """Fill a slot on 1998-01-01 with a person hired before.

        Args:
            slot: A slot of the starting structure.
        """
        rng = self.rng
        managerial = self.role_info[slot.role][2]
        years = rng.uniform(1, 14) if managerial else rng.expovariate(1 / 3.5)
        hire = ref.START - dt.timedelta(days=int(min(years, 12.9) * 365) + rng.randint(1, 60))
        site_kind = slot.unit.site[0] if slot.unit.site else None
        person = self.new_person(slot.role, hire, "Permanent", site_kind)
        current = self.starting_salary(slot.role, person.talent)
        years_before = (ref.START - hire).days / 365
        person.salaries.append((hire, round(current * 0.97**years_before, -1), "Hire"))
        last_review = dt.date(1997, 4, 1)
        if hire < last_review:
            person.salaries.append((last_review, current, "Annual review"))
        self.start_tenure(person, slot, hire, "Hire")

    def hire(self, slot: Slot, day: dt.date, contract: str) -> Person:
        """Hire a person from outside into a slot.

        Args:
            slot: The vacant slot.
            day: The hire date.
            contract: Permanent, Fixed-term or Seasonal.

        Returns:
            The new person.
        """
        site_kind = slot.unit.site[0] if slot.unit.site else None
        person = self.new_person(slot.role, day, contract, site_kind)
        person.salaries.append((day, self.starting_salary(slot.role, person.talent), "Hire"))
        if contract == "Fixed-term":
            person.planned_end = day + dt.timedelta(days=364)
        self.start_tenure(person, slot, day, "Hire")
        return person

    def active(self, day: dt.date) -> list[Person]:
        """Return the people employed on a day.

        Args:
            day: The day.

        Returns:
            The people with a tenure on that day.
        """
        return [person for person in self.people if person.tenure_on(day)]

    def terminate(self, person: Person, day: dt.date, reason: str, reopen: bool) -> None:
        """End the employment of a person.

        Args:
            person: The member of staff.
            day: The last day of work.
            reason: The termination reason.
            reopen: True to open a position for the slot left vacant.
        """
        tenure = person.tenures[-1]
        tenure.end = day
        person.end = day
        person.end_reason = reason
        if reopen and tenure.slot.unit.closed is None:
            opened = max(tenure.start, day - dt.timedelta(days=self.rng.randint(0, 21)))
            self.open_position(tenure.slot, opened)

    # --- positions -----------------------------------------------------------------

    def open_position(self, slot: Slot, opened: dt.date, fill_day: dt.date | None = None):
        """Open a position for a vacant slot.

        Args:
            slot: The slot to fill.
            opened: The day the position opens.
            fill_day: The day it will be filled; default: 15 to 90 days later (managers
                30 to 120).
        """
        if fill_day is None:
            managerial = self.role_info[slot.role][2]
            low, high = (30, 120) if managerial else (15, 90)
            fill_day = opened + dt.timedelta(days=self.rng.randint(low, high))
        position = Position(len(self.positions) + 1, slot, opened, fill_day)
        self.positions.append(position)
        self.pending.append(position)

    def internal_candidates(self, slot: Slot, day: dt.date) -> list[Person]:
        """Return the people who can be promoted into a slot on a day.

        Args:
            slot: The vacant slot.
            day: The day of the promotion.

        Returns:
            The holders of the feeder roles in the unit and its child units, for at
            least a year in their role.
        """
        feeders = ref.FEEDERS.get(slot.role, [])
        units = {slot.unit.key} | {child.key for child in self.children(slot.unit)}
        candidates = []
        for person in self.people:
            tenure = person.tenure_on(day)
            if tenure is None or tenure.slot.seasonal or tenure.slot.unit.key not in units:
                continue
            if tenure.slot.role in feeders and (day - tenure.start).days >= 365:
                candidates.append(person)
        return candidates

    def fill(self, position: Position) -> None:
        """Fill a position: cancel it, promote someone or hire from outside.

        Args:
            position: A pending position whose fill day has come.
        """
        slot, day = position.slot, position.fill_day
        if slot.unit.closed is not None and day > slot.unit.closed:
            position.status, position.closed = "Cancelled", slot.unit.closed
            return
        if not slot.seasonal and self.rng.random() < 0.04:
            position.status, position.closed = "Cancelled", day
            self.open_position(slot, day + dt.timedelta(days=self.rng.randint(10, 40)))
            return
        candidates = self.internal_candidates(slot, day)
        share = 0.65 if self.role_info[slot.role][2] else 0.4
        if candidates and self.rng.random() < share:
            shortlist = self.rng.sample(candidates, min(4, len(candidates)))
            chosen = max(shortlist, key=lambda person: person.talent)
            position.internal = [p.key for p in shortlist if p is not chosen]
            self.promote(chosen, slot, day)
        else:
            contract = "Seasonal" if slot.seasonal else "Permanent"
            if not slot.seasonal and not self.role_info[slot.role][2] and self.rng.random() < 0.1:
                contract = "Fixed-term"
            chosen = self.hire(slot, day, contract)
        position.status, position.closed, position.filled_by = "Filled", day, chosen.key

    def promote(self, person: Person, slot: Slot, day: dt.date) -> None:
        """Move a person into a higher slot and open a position for their old slot.

        Args:
            person: The promoted person.
            slot: The new slot.
            day: The first day in the new slot.
        """
        old = person.tenure_on(day)
        old.end = day - dt.timedelta(days=1)
        self.start_tenure(person, slot, day, "Promotion")
        # a promotion makes a fixed-term contract permanent
        person.contract, person.planned_end = "Permanent", None
        minimum, maximum, _bonus = self.grade(slot.role)
        raised = person.salary_on(old.end) * self.rng.uniform(1.08, 1.15)
        salary = min(maximum, max(raised, minimum * self.rng.uniform(1.0, 1.08)))
        person.salaries.append((day, round(salary, -1), "Promotion"))
        if old.slot.unit.closed is None:
            self.open_position(old.slot, day)

    # --- the yearly and monthly events --------------------------------------------------

    def leave_probability(self, person: Person, day: dt.date) -> float:
        """Return the monthly probability that a person leaves.

        Args:
            person: An active member of staff.
            day: A day of the month.

        Returns:
            Higher for the hourly site roles, lower for the managers.
        """
        title = person.tenure_on(day).slot.role
        family, _grade, managerial, hourly = self.role_info[title]
        if managerial:
            return 0.005
        if hourly and family in ("Retail", "Customer Service"):
            return 0.017
        return 0.011 if hourly else 0.007

    def monthly_departures(self, year: int, month: int) -> None:
        """Let some people leave during a month.

        Args:
            year: The year.
            month: The month.
        """
        first, last = dt.date(year, month, 1), month_end(year, month)
        for person in self.active(first):
            if person.planned_end and person.planned_end <= last:
                seasonal = person.contract == "Seasonal"
                self.terminate(person, person.planned_end, "End of contract", not seasonal)
                continue
            if person.contract == "Seasonal":
                continue
            age = (first - person.birth).days / 365
            if age >= 62 and self.rng.random() < 0.05:
                self.terminate(person, last, "Retirement", True)
            elif self.rng.random() < self.leave_probability(person, first):
                day = dt.date(year, month, self.rng.randint(1, last.day))
                # only in the current tenure: not before a promotion of this month
                if day > person.tenures[-1].start:
                    reason = self.rng.choices(
                        ["Resignation", "Dismissal", "Mutual agreement"], [0.8, 0.12, 0.08]
                    )[0]
                    self.terminate(person, day, reason, True)

    def season(self, year: int) -> None:
        """Open the seasonal positions of the shops for November and December.

        Args:
            year: The year of the season.
        """
        for unit in self.units:
            if unit.site and unit.site[0] == "shop":
                for _ in range(self.rng.randint(18, 30)):
                    slot = Slot(unit, "Sales Associate", seasonal=True)
                    self.slots.append(slot)
                    opened = dt.date(year, 9, 15) + dt.timedelta(days=self.rng.randint(0, 30))
                    fill_day = dt.date(year, 11, self.rng.randint(1, 20))
                    self.open_position(slot, opened, fill_day)

    def growth(self, year: int) -> None:
        """Add the new slots of the online units in January.

        Args:
            year: The year.
        """
        for unit_name, role in ref.GROWTH.items():
            unit = self.unit_named(unit_name)
            for _ in range(self.rng.randint(2, 3)):
                slot = Slot(unit, role)
                self.slots.append(slot)
                self.open_position(slot, dt.date(year, 1, self.rng.randint(5, 25)))

    def restructure(self) -> None:
        """Close the Catalog Order Processing department.

        Its clerks move to the contact center teams as agents; its manager is made
        redundant.
        """
        unit = self.unit_named(ref.CLOSED_UNIT)
        unit.closed = ref.CLOSURE_DATE
        teams = [u for u in self.units if u.site and u.site[0] == "center"]
        day = ref.CLOSURE_DATE + dt.timedelta(days=1)
        moved = 0
        for person in self.active(ref.CLOSURE_DATE):
            tenure = person.tenures[-1]
            if tenure.slot.unit is not unit or tenure.end is not None:
                continue
            if tenure.slot.role == unit.manager_role:
                self.terminate(person, ref.CLOSURE_DATE, "Redundancy", False)
                continue
            tenure.end = ref.CLOSURE_DATE
            slot = Slot(teams[moved % len(teams)], "Customer Service Agent")
            self.slots.append(slot)
            self.start_tenure(person, slot, day, "Restructuring")
            moved += 1

    def reviews(self, year: int) -> None:
        """Rate the people employed at the end of a year and hired by July.

        Args:
            year: The year reviewed.
        """
        day = dt.date(year, 12, 31)
        for person in self.active(day):
            if person.contract == "Seasonal" or person.hire > dt.date(year, 7, 1):
                continue
            score = 0.8 * person.talent + self.rng.gauss(0, 0.6)
            rating = 1 + sum(score >= limit for limit in (-1.5, -0.6, 0.6, 1.4))
            person.ratings[year] = rating

    def salary_reviews(self, year: int) -> None:
        """Raise the salaries on April 1st, by the rating of the year before.

        Args:
            year: The year of the raise.
        """
        day = dt.date(year, 4, 1)
        raise_by_rating = {1: 0.0, 2: 0.01, 3: 0.025, 4: 0.04, 5: 0.06}
        for person in self.active(day):
            if person.contract == "Seasonal" or person.hire >= dt.date(year, 1, 1):
                continue
            rating = person.ratings.get(year - 1, 3)
            share = max(0.0, raise_by_rating[rating] + self.rng.gauss(0, 0.004))
            _minimum, maximum, _bonus = self.grade(person.tenure_on(day).slot.role)
            salary = min(maximum * 1.05, person.salary_on(day) * (1 + share))
            if share > 0:
                person.salaries.append((day, round(salary, -1), "Annual review"))

    def market_adjustment(self) -> None:
        """Raise by 7% the salaries of the Technology family on 2000-07-01."""
        day = dt.date(2000, 7, 1)
        for person in self.active(day):
            if self.role_info[person.tenure_on(day).slot.role][0] == "Technology":
                salary = round(person.salary_on(day) * 1.07, -1)
                person.salaries.append((day, salary, "Market adjustment"))

    def run(self) -> None:
        """Simulate the period month by month."""
        for year, month in months():
            if month == 1 and year > ref.START.year:
                self.growth(year)
            if month == 4:
                self.salary_reviews(year)
            if (year, month) == (2000, 7):
                self.market_adjustment()
            if month == 10:
                self.season(year)
            last = month_end(year, month)
            for position in sorted(self.pending, key=lambda p: (p.fill_day, p.key)):
                if position.fill_day <= last:
                    self.pending.remove(position)
                    self.fill(position)
                    if position.slot.seasonal and position.filled_by:
                        end = dt.date(year + 1, 1, self.rng.randint(5, 20))
                        self.people[position.filled_by - 1].planned_end = end
            self.monthly_departures(year, month)
            if (year, month) == (ref.CLOSURE_DATE.year, ref.CLOSURE_DATE.month):
                self.restructure()
            if month == 12:
                self.reviews(year)
        for person in self.people:
            if person.planned_end and person.planned_end > ref.END:
                person.planned_end = None

    # --- managers ---------------------------------------------------------------------

    def unit_manager(self, unit: Unit, day: dt.date, exclude: int) -> int | None:
        """Return the manager of a unit on a day, going up while the role is vacant.

        Args:
            unit: The unit.
            day: The day.
            exclude: A staff key that cannot be its own manager.

        Returns:
            The staff key of the manager, or None above the Chief Executive.
        """
        current: Unit | None = unit
        while current is not None:
            for slot in self.manager_slots.get(current.key, []):
                holder = slot.holder(day)
                if holder is not None and holder != exclude:
                    return holder
            current = self.units[current.parent - 1] if current.parent else None
        return None

    def manager_of(self, person: Person, day: dt.date) -> int | None:
        """Return the line manager of a person on a day.

        Args:
            person: The member of staff.
            day: A day of their employment.

        Returns:
            The staff key of the manager of their unit, or of the parent unit for the
            unit manager; None for the Chief Executive.
        """
        tenure = person.tenure_on(day)
        if tenure is None:
            return None
        unit = tenure.slot.unit
        if tenure.slot.role == unit.manager_role:
            if unit.parent is None:
                return None
            unit = self.units[unit.parent - 1]
        return self.unit_manager(unit, day, person.key)


def poisson(rng: random.Random, mean: float) -> int:
    """Draw a Poisson number.

    Args:
        rng: The random generator.
        mean: The expected value.

    Returns:
        A non-negative integer.
    """
    limit, count, product = math.exp(-mean), 0, rng.random()
    while product > limit:
        count += 1
        product *= rng.random()
    return count
