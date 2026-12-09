-- AI Document Analyser - MySQL Workbench Schema
-- Compatible with MySQL 8.0+ (InnoDB + utf8mb4 + FULLTEXT + JSON)
-- You can open and execute this script directly in MySQL Workbench.

CREATE DATABASE IF NOT EXISTS `ai_doc_analyser`
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE `ai_doc_analyser`;

CREATE TABLE IF NOT EXISTS `documents` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `title` VARCHAR(255) NOT NULL,
  `filename` VARCHAR(255) NOT NULL,
  `file_type` VARCHAR(32) NOT NULL,
  `file_size_bytes` BIGINT UNSIGNED NOT NULL DEFAULT 0,
  `content_hash` CHAR(64) NOT NULL,
  `page_count` INT UNSIGNED NOT NULL DEFAULT 1,
  `word_count` INT UNSIGNED NOT NULL DEFAULT 0,
  `extracted_text` LONGTEXT NOT NULL,
  `status` ENUM('processed', 'failed') NOT NULL DEFAULT 'processed',
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_documents_created_at` (`created_at`),
  KEY `idx_documents_file_type` (`file_type`),
  KEY `idx_documents_content_hash` (`content_hash`),
  FULLTEXT KEY `ft_documents_search` (`title`, `filename`, `extracted_text`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `document_analyses` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `document_id` BIGINT UNSIGNED NOT NULL,
  `provider` VARCHAR(32) NOT NULL,
  `model_name` VARCHAR(120) NOT NULL,
  `summary` TEXT NOT NULL,
  `key_insights` JSON NOT NULL,
  `topics` JSON NOT NULL,
  `entities` JSON NOT NULL,
  `sentiment` VARCHAR(32) NOT NULL DEFAULT 'neutral',
  `reading_time_minutes` DECIMAL(6,2) NOT NULL DEFAULT 0.00,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_analyses_doc_created` (`document_id`, `created_at`),
  FULLTEXT KEY `ft_analyses_summary` (`summary`),
  CONSTRAINT `fk_analyses_document`
    FOREIGN KEY (`document_id`) REFERENCES `documents` (`id`)
    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS `document_qa_history` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `document_id` BIGINT UNSIGNED NOT NULL,
  `question` TEXT NOT NULL,
  `answer` LONGTEXT NOT NULL,
  `provider` VARCHAR(32) NOT NULL,
  `model_name` VARCHAR(120) NOT NULL,
  `confidence` DECIMAL(4,2) NOT NULL DEFAULT 0.00,
  `citations` JSON NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_qa_doc_created` (`document_id`, `created_at`),
  CONSTRAINT `fk_qa_document`
    FOREIGN KEY (`document_id`) REFERENCES `documents` (`id`)
    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE OR REPLACE VIEW `v_document_overview` AS
SELECT
  d.`id`,
  d.`title`,
  d.`filename`,
  d.`file_type`,
  d.`file_size_bytes`,
  d.`page_count`,
  d.`word_count`,
  d.`status`,
  d.`created_at`,
  d.`updated_at`,
  a.`id` AS `latest_analysis_id`,
  a.`provider` AS `latest_provider`,
  a.`model_name` AS `latest_model_name`,
  a.`summary` AS `latest_summary`,
  a.`sentiment` AS `latest_sentiment`,
  a.`reading_time_minutes`,
  (SELECT COUNT(*) FROM `document_qa_history` q WHERE q.`document_id` = d.`id`) AS `qa_count`
FROM `documents` d
LEFT JOIN `document_analyses` a
  ON a.`id` = (
    SELECT a2.`id`
    FROM `document_analyses` a2
    WHERE a2.`document_id` = d.`id`
    ORDER BY a2.`created_at` DESC, a2.`id` DESC
    LIMIT 1
  );
