-- SQL 产物（脱敏样例）：血药浓度分析结果表
-- 注意：本产物遗漏了 required.json 中声明的 weight_kg 列，供 dbcheck 演示 COLUMN_MISSING
CREATE TABLE pk_concentration (
  subject_id TEXT PRIMARY KEY,
  dose_group TEXT NOT NULL,
  conc_ng_ml REAL NOT NULL,
  collection_date TEXT
);
