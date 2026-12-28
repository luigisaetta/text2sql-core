-- The 14 synthetic HR tables added to the schema TPCDS (business names), with their
-- primary keys. Run as TPCDS by load_hr.py; the foreign keys are added after the load.
-- The data covers 1998-2002, the years of the TPC-DS sales.

create table ORG_UNITS (
    UNIT_KEY            number(6)      not null,
    UNIT_CODE           varchar2(12)   not null,
    UNIT_NAME           varchar2(80)   not null,
    PARENT_UNIT_KEY     number(6),
    UNIT_LEVEL          number(1)      not null,
    FUNCTION_AREA       varchar2(30)   not null,
    COST_CENTER_CODE    varchar2(10)   not null,
    CREATED_DATE        date           not null,
    CLOSED_DATE         date,
    primary key (UNIT_KEY)
);

create table PAY_GRADES (
    GRADE_KEY           number(4)      not null,
    GRADE_CODE          varchar2(4)    not null,
    MIN_ANNUAL_SALARY   number(10,2)   not null,
    MAX_ANNUAL_SALARY   number(10,2)   not null,
    BONUS_TARGET_PERCENTAGE number(5,2) not null,
    primary key (GRADE_KEY)
);

create table JOB_ROLES (
    ROLE_KEY            number(4)      not null,
    ROLE_CODE           varchar2(10)   not null,
    ROLE_TITLE          varchar2(60)   not null,
    JOB_FAMILY          varchar2(30)   not null,
    GRADE_KEY           number(4)      not null,
    IS_MANAGERIAL       char(1)        not null,
    IS_HOURLY           char(1)        not null,
    primary key (ROLE_KEY)
);

create table STAFF_MEMBERS (
    STAFF_KEY           number(8)      not null,
    STAFF_CODE          varchar2(10)   not null,
    FIRST_NAME          varchar2(30)   not null,
    LAST_NAME           varchar2(30)   not null,
    GENDER              char(1)        not null,
    BIRTH_DATE          date           not null,
    HIRE_DATE           date           not null,
    TERMINATION_DATE    date,
    TERMINATION_REASON  varchar2(30),
    CONTRACT_TYPE       varchar2(12)   not null,
    WORK_PATTERN        varchar2(10)   not null,
    FTE                 number(3,2)    not null,
    LINE_MANAGER_KEY    number(8),
    HOME_STATE          char(2)        not null,
    primary key (STAFF_KEY)
);

create table STAFF_ASSIGNMENTS (
    ASSIGNMENT_KEY      number(8)      not null,
    STAFF_KEY           number(8)      not null,
    UNIT_KEY            number(6)      not null,
    ROLE_KEY            number(4)      not null,
    SHOP_KEY            number(38),
    DEPOT_KEY           number(38),
    CONTACT_CENTER_KEY  number(38),
    VALID_FROM          date           not null,
    VALID_TO            date,
    ASSIGNMENT_REASON   varchar2(20)   not null,
    primary key (ASSIGNMENT_KEY)
);

create table SALARY_CHANGES (
    CHANGE_KEY          number(8)      not null,
    STAFF_KEY           number(8)      not null,
    EFFECTIVE_DATE      date           not null,
    ANNUAL_BASE_SALARY  number(10,2)   not null,
    CHANGE_REASON       varchar2(20)   not null,
    CURRENCY_CODE       char(3)        not null,
    primary key (CHANGE_KEY)
);

create table MONTHLY_PAYROLL (
    PAYROLL_KEY         number(10)     not null,
    STAFF_KEY           number(8)      not null,
    PAY_DATE_KEY        number(38)     not null,
    BASE_PAY            number(10,2)   not null,
    OVERTIME_HOURS      number(6,2)    not null,
    OVERTIME_PAY        number(10,2)   not null,
    BONUS_PAY           number(10,2)   not null,
    GROSS_PAY           number(10,2)   not null,
    TAX_WITHHELD        number(10,2)   not null,
    BENEFITS_DEDUCTION  number(10,2)   not null,
    NET_PAY             number(10,2)   not null,
    primary key (PAYROLL_KEY)
);

create table ABSENCE_TYPES (
    ABSENCE_TYPE_KEY    number(4)      not null,
    TYPE_CODE           varchar2(6)    not null,
    TYPE_NAME           varchar2(40)   not null,
    IS_PAID             char(1)        not null,
    IS_SICKNESS         char(1)        not null,
    primary key (ABSENCE_TYPE_KEY)
);

create table ABSENCES (
    ABSENCE_KEY         number(10)     not null,
    STAFF_KEY           number(8)      not null,
    ABSENCE_TYPE_KEY    number(4)      not null,
    START_DATE          date           not null,
    END_DATE            date           not null,
    WORKING_DAYS        number(5,1)    not null,
    STATUS              varchar2(10)   not null,
    APPROVED_BY_KEY     number(8),
    primary key (ABSENCE_KEY)
);

create table PERFORMANCE_REVIEWS (
    REVIEW_KEY          number(8)      not null,
    STAFF_KEY           number(8)      not null,
    REVIEWER_KEY        number(8),
    REVIEW_YEAR         number(4)      not null,
    RATING              number(1)      not null,
    POTENTIAL           varchar2(6)    not null,
    REVIEW_DATE         date           not null,
    primary key (REVIEW_KEY)
);

create table TRAINING_COURSES (
    COURSE_KEY          number(6)      not null,
    COURSE_CODE         varchar2(10)   not null,
    COURSE_TITLE        varchar2(80)   not null,
    CATEGORY            varchar2(20)   not null,
    DURATION_HOURS      number(5,1)    not null,
    COST_PER_PARTICIPANT number(8,2)   not null,
    IS_MANDATORY        char(1)        not null,
    primary key (COURSE_KEY)
);

create table COURSE_ENROLLMENTS (
    ENROLLMENT_KEY      number(10)     not null,
    COURSE_KEY          number(6)      not null,
    STAFF_KEY           number(8)      not null,
    START_DATE_KEY      number(38)     not null,
    COMPLETION_DATE     date,
    OUTCOME             varchar2(12)   not null,
    SCORE               number(3),
    primary key (ENROLLMENT_KEY)
);

create table OPEN_POSITIONS (
    POSITION_KEY        number(8)      not null,
    POSITION_CODE       varchar2(12)   not null,
    ROLE_KEY            number(4)      not null,
    UNIT_KEY            number(6)      not null,
    SHOP_KEY            number(38),
    DEPOT_KEY           number(38),
    CONTACT_CENTER_KEY  number(38),
    OPENED_DATE         date           not null,
    CLOSED_DATE         date,
    STATUS              varchar2(10)   not null,
    FILLED_BY_KEY       number(8),
    primary key (POSITION_KEY)
);

create table CANDIDATE_APPLICATIONS (
    APPLICATION_KEY     number(10)     not null,
    POSITION_KEY        number(8)      not null,
    CANDIDATE_CODE      varchar2(12)   not null,
    SOURCE_CHANNEL      varchar2(20)   not null,
    APPLIED_DATE        date           not null,
    STAGE_REACHED       varchar2(12)   not null,
    OUTCOME             varchar2(16)   not null,
    STAFF_KEY           number(8),
    primary key (APPLICATION_KEY)
);
