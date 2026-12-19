-- 匯率 (2026-12-19): the bank board and the market mid-rate of one day are kept side by side. The board row
-- used to replace the market one, leaving 匯率異動 (which compares market rates) with stale days only.
CREATE TABLE fx_rates_new (
    currency TEXT NOT NULL,                  -- 1 unit of this currency in TWD
    date     TEXT NOT NULL,
    rate     TEXT NOT NULL,                  -- bank board: what the bank pays (valuation)
    sell     TEXT,                           -- bank board: what the bank charges
    source   TEXT NOT NULL DEFAULT 'yahoo',  -- yahoo / cathay
    PRIMARY KEY (currency, date, source)
);
INSERT INTO fx_rates_new (currency, date, rate, sell, source) SELECT currency, date, rate, sell, source FROM fx_rates;
DROP TABLE fx_rates;
ALTER TABLE fx_rates_new RENAME TO fx_rates;
