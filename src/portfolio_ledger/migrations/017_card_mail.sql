-- 刷卡帶入 (2027-01-01): card charges read from the banks' notices in Apple Mail, until they are recorded or skipped.
-- Nothing of a mail itself is kept: no text, subject, sender or Message-ID (only a hash of it).
-- bank: a code in services/card_banks.py. Empty text = that bank doesn't say, or left it out.
CREATE TABLE card_mails (                    -- mail already looked at, so it isn't read again
    ref       TEXT PRIMARY KEY,              -- one copy of a mail in Apple Mail: its number and when it came in
    bank      TEXT NOT NULL,
    message   TEXT NOT NULL,                 -- hash of the Message-ID, the same for every copy; '' = not known yet
    day       TEXT NOT NULL,                 -- received
    status    TEXT NOT NULL,                 -- ok / unreadable / partial (not fully downloaded) / failed (can't be opened)
    version   INTEGER NOT NULL,              -- of the bank's parser that read it; a newer one reads it again
    dismissed INTEGER NOT NULL DEFAULT 0     -- not ok, and the user has seen it
);
CREATE INDEX card_mails_message ON card_mails (message);
CREATE TABLE card_numbers (                  -- last four digits of a card -> the credit card account
    bank       TEXT NOT NULL,
    last4      TEXT NOT NULL,
    account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    start_date TEXT NOT NULL,                -- charges before it are not listed
    ignored    INTEGER NOT NULL DEFAULT 0,   -- not to be brought in
    PRIMARY KEY (bank, last4)
);
CREATE TABLE card_charges (                  -- waiting: in card_sources, tx_id NULL and not skipped
    id       INTEGER PRIMARY KEY AUTOINCREMENT,  -- never used again: a list still on screen must not point at another charge
    bank     TEXT NOT NULL,
    last4    TEXT NOT NULL,
    date     TEXT NOT NULL,                  -- authorised on
    time     TEXT NOT NULL,
    region   TEXT NOT NULL,                  -- TW, or the country
    currency TEXT NOT NULL,
    amount   TEXT NOT NULL,
    merchant TEXT NOT NULL,
    category TEXT NOT NULL,                  -- the bank's
    refund   INTEGER NOT NULL,               -- a charge and its refund may be alike in everything else: two rows
    seq      INTEGER NOT NULL,               -- among equal charges in one mail
    mail     TEXT NOT NULL,                  -- card_mails.message when there is no time: only the mail tells equal charges apart then
    skipped  INTEGER NOT NULL DEFAULT 0,
    recorded INTEGER NOT NULL DEFAULT 0,     -- ever recorded: with tx_id NULL again, that entry was deleted
    tx_id    INTEGER UNIQUE REFERENCES transactions(id) ON DELETE SET NULL,
    UNIQUE (bank, last4, date, time, region, currency, amount, merchant, refund, seq, mail)
);
CREATE TABLE card_sources (                  -- which mails have a charge, going by the last time each was read
    charge_id INTEGER NOT NULL REFERENCES card_charges(id) ON DELETE CASCADE,
    message   TEXT NOT NULL,                 -- card_mails.message
    PRIMARY KEY (charge_id, message)
);
