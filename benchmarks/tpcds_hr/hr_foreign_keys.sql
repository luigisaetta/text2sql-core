-- The foreign keys of the HR tables, added by load_hr.py after the load and validated:
-- the generator writes consistent data. SHOPS, DEPOTS, CONTACT_CENTERS and CALENDAR are
-- the TPC-DS tables with the business names.

alter table ORG_UNITS add constraint HR_UNIT_PARENT foreign key (PARENT_UNIT_KEY) references ORG_UNITS (UNIT_KEY);
alter table JOB_ROLES add constraint HR_ROLE_GRADE foreign key (GRADE_KEY) references PAY_GRADES (GRADE_KEY);
alter table STAFF_MEMBERS add constraint HR_STAFF_MANAGER foreign key (LINE_MANAGER_KEY) references STAFF_MEMBERS (STAFF_KEY);
alter table STAFF_ASSIGNMENTS add constraint HR_ASSIGN_STAFF foreign key (STAFF_KEY) references STAFF_MEMBERS (STAFF_KEY);
alter table STAFF_ASSIGNMENTS add constraint HR_ASSIGN_UNIT foreign key (UNIT_KEY) references ORG_UNITS (UNIT_KEY);
alter table STAFF_ASSIGNMENTS add constraint HR_ASSIGN_ROLE foreign key (ROLE_KEY) references JOB_ROLES (ROLE_KEY);
alter table STAFF_ASSIGNMENTS add constraint HR_ASSIGN_SHOP foreign key (SHOP_KEY) references SHOPS (SHOP_KEY);
alter table STAFF_ASSIGNMENTS add constraint HR_ASSIGN_DEPOT foreign key (DEPOT_KEY) references DEPOTS (DEPOT_KEY);
alter table STAFF_ASSIGNMENTS add constraint HR_ASSIGN_CENTER foreign key (CONTACT_CENTER_KEY) references CONTACT_CENTERS (CONTACT_CENTER_KEY);
alter table SALARY_CHANGES add constraint HR_SALARY_STAFF foreign key (STAFF_KEY) references STAFF_MEMBERS (STAFF_KEY);
alter table MONTHLY_PAYROLL add constraint HR_PAYROLL_STAFF foreign key (STAFF_KEY) references STAFF_MEMBERS (STAFF_KEY);
alter table MONTHLY_PAYROLL add constraint HR_PAYROLL_DATE foreign key (PAY_DATE_KEY) references CALENDAR (DATE_KEY);
alter table ABSENCES add constraint HR_ABSENCE_STAFF foreign key (STAFF_KEY) references STAFF_MEMBERS (STAFF_KEY);
alter table ABSENCES add constraint HR_ABSENCE_TYPE foreign key (ABSENCE_TYPE_KEY) references ABSENCE_TYPES (ABSENCE_TYPE_KEY);
alter table ABSENCES add constraint HR_ABSENCE_APPROVER foreign key (APPROVED_BY_KEY) references STAFF_MEMBERS (STAFF_KEY);
alter table PERFORMANCE_REVIEWS add constraint HR_REVIEW_STAFF foreign key (STAFF_KEY) references STAFF_MEMBERS (STAFF_KEY);
alter table PERFORMANCE_REVIEWS add constraint HR_REVIEW_REVIEWER foreign key (REVIEWER_KEY) references STAFF_MEMBERS (STAFF_KEY);
alter table COURSE_ENROLLMENTS add constraint HR_ENROLL_COURSE foreign key (COURSE_KEY) references TRAINING_COURSES (COURSE_KEY);
alter table COURSE_ENROLLMENTS add constraint HR_ENROLL_STAFF foreign key (STAFF_KEY) references STAFF_MEMBERS (STAFF_KEY);
alter table COURSE_ENROLLMENTS add constraint HR_ENROLL_DATE foreign key (START_DATE_KEY) references CALENDAR (DATE_KEY);
alter table OPEN_POSITIONS add constraint HR_POSITION_ROLE foreign key (ROLE_KEY) references JOB_ROLES (ROLE_KEY);
alter table OPEN_POSITIONS add constraint HR_POSITION_UNIT foreign key (UNIT_KEY) references ORG_UNITS (UNIT_KEY);
alter table OPEN_POSITIONS add constraint HR_POSITION_SHOP foreign key (SHOP_KEY) references SHOPS (SHOP_KEY);
alter table OPEN_POSITIONS add constraint HR_POSITION_DEPOT foreign key (DEPOT_KEY) references DEPOTS (DEPOT_KEY);
alter table OPEN_POSITIONS add constraint HR_POSITION_CENTER foreign key (CONTACT_CENTER_KEY) references CONTACT_CENTERS (CONTACT_CENTER_KEY);
alter table OPEN_POSITIONS add constraint HR_POSITION_FILLED foreign key (FILLED_BY_KEY) references STAFF_MEMBERS (STAFF_KEY);
alter table CANDIDATE_APPLICATIONS add constraint HR_APPLICATION_POSITION foreign key (POSITION_KEY) references OPEN_POSITIONS (POSITION_KEY);
alter table CANDIDATE_APPLICATIONS add constraint HR_APPLICATION_STAFF foreign key (STAFF_KEY) references STAFF_MEMBERS (STAFF_KEY);
