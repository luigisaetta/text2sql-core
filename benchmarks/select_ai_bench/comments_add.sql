-- ADD the comments on the dates of TPCDS, for the Select AI comparison.
-- Added on 2026-12-21: before, TPCDS had no table or column comments at all.
-- Run as TPCDS (or a user with COMMENT ANY TABLE), then recreate the Select AI profile:
--   scripts/select_ai_eval.sh profile
-- Note: `t2sql index` reads the comments too: a reindex while they are present changes
-- the summaries of the text2sql-core index.


-- the calendar
COMMENT ON TABLE TPCDS.CALENDAR IS 'Calendar of the dates, one row per day: year, quarter, month, week, day name, weekend and holiday flags, fiscal year. The sales, returns, stock and other tables refer to it with their *_DATE_KEY columns: join on DATE_KEY to filter or group by year, quarter, month or day.';
COMMENT ON COLUMN TPCDS.CALENDAR.DATE_KEY IS 'Surrogate key of the day: a sequence number, not a YYYYMMDD date. The *_DATE_KEY columns of the other tables refer to it.';
COMMENT ON COLUMN TPCDS.CALENDAR.CALENDAR_DATE IS 'The date of the day.';
COMMENT ON COLUMN TPCDS.CALENDAR.YEAR IS 'Calendar year, e.g. 2001.';
COMMENT ON COLUMN TPCDS.CALENDAR.QUARTER IS 'Quarter of the year, 1 to 4.';
COMMENT ON COLUMN TPCDS.CALENDAR.MONTH IS 'Month of the year, 1 to 12.';

-- the date keys of the other tables
COMMENT ON COLUMN TPCDS.CAMPAIGNS.END_DATE_KEY IS 'Key of the end day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.CAMPAIGNS.START_DATE_KEY IS 'Key of the start day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.CATALOG_ORDER_LINES.SHIP_DATE_KEY IS 'Key of the ship day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.CATALOG_ORDER_LINES.SOLD_DATE_KEY IS 'Key of the sale day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.CATALOG_ORDER_RETURNS.RETURNED_DATE_KEY IS 'Key of the return day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.CATALOG_PAGES.END_DATE_KEY IS 'Key of the end day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.CATALOG_PAGES.START_DATE_KEY IS 'Key of the start day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.CLIENTS.FIRST_SALES_DATE_KEY IS 'Key of the first sale day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.CLIENTS.FIRST_SHIPTO_DATE_KEY IS 'Key of the first ship-to day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.CONTACT_CENTERS.CLOSED_DATE_KEY IS 'Key of the closing day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.CONTACT_CENTERS.OPEN_DATE_KEY IS 'Key of the opening day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.ONLINE_ORDER_LINES.SHIP_DATE_KEY IS 'Key of the ship day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.ONLINE_ORDER_LINES.SOLD_DATE_KEY IS 'Key of the sale day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.ONLINE_RETURNS.RETURNED_DATE_KEY IS 'Key of the return day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.SHOPS.CLOSED_DATE_KEY IS 'Key of the closing day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.SHOP_RECEIPT_LINES.SOLD_DATE_KEY IS 'Key of the sale day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.SHOP_RETURNS.RETURNED_DATE_KEY IS 'Key of the return day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.SITE_PAGES.ACCESS_DATE_KEY IS 'Key of the access day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.SITE_PAGES.CREATION_DATE_KEY IS 'Key of the creation day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.STOCK_SNAPSHOTS.DATE_KEY IS 'Key of the snapshot day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.WEBSITES.CLOSE_DATE_KEY IS 'Key of the closing day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
COMMENT ON COLUMN TPCDS.WEBSITES.OPEN_DATE_KEY IS 'Key of the opening day: join to CALENDAR.DATE_KEY for the date, year, quarter or month (it is not a YYYYMMDD date).';
