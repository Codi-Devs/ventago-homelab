-- Run once on the lab MySQL 8 instance, including already initialized volumes.
CREATE DATABASE IF NOT EXISTS ventago_marketing CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;
USE ventago_marketing;
CREATE TABLE IF NOT EXISTS daily_reports (
  report VARCHAR(24) NOT NULL CHECK (report='conversions'),
  report_day DATE NOT NULL,
  collected_at DATETIME(6) NOT NULL COMMENT 'UTC',
  limited BOOLEAN NOT NULL,
  metrics JSON NOT NULL,
  PRIMARY KEY (report, report_day)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS sync_state (
  report VARCHAR(24) PRIMARY KEY CHECK (report='conversions'),
  through_day DATE NOT NULL,
  completed_at DATETIME(6) NOT NULL COMMENT 'UTC'
) ENGINE=InnoDB;
