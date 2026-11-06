-- Curriculum migration for PSU Pulse
-- Safe to run more than once (IF NOT EXISTS / idempotent ALTERs).
-- Run against the psupulse database (phpMyAdmin or mysql CLI).

-- --------------------------------------------------------
-- Table: curriculum
-- --------------------------------------------------------

CREATE TABLE IF NOT EXISTS `curriculum` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `program` varchar(20) NOT NULL DEFAULT 'BSIT',
  `track` varchar(10) NOT NULL,
  `year_level` int(11) NOT NULL,
  `semester` int(11) NOT NULL,
  `course_code` varchar(30) NOT NULL,
  `course_title` varchar(150) NOT NULL,
  `units` int(11) NOT NULL,
  `feedback_eligible` tinyint(1) NOT NULL DEFAULT 1,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_curriculum_course` (`program`, `track`, `course_code`),
  UNIQUE KEY `uq_curriculum_course_code` (`course_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- --------------------------------------------------------
-- users: track, year_level, semester
-- --------------------------------------------------------

ALTER TABLE `users` ADD COLUMN IF NOT EXISTS `track` varchar(10) NULL AFTER `last_login`;
ALTER TABLE `users` ADD COLUMN IF NOT EXISTS `year_level` int(11) NULL AFTER `track`;
ALTER TABLE `users` ADD COLUMN IF NOT EXISTS `semester` int(11) NULL AFTER `year_level`;

-- --------------------------------------------------------
-- feedback: course_code, year_level, semester (nullable)
-- Make unit_id nullable so course feedback can reference course_code instead.
-- --------------------------------------------------------

ALTER TABLE `feedback` ADD COLUMN IF NOT EXISTS `course_code` varchar(30) NULL AFTER `submitted_on`;
ALTER TABLE `feedback` ADD COLUMN IF NOT EXISTS `year_level` int(11) NULL AFTER `course_code`;
ALTER TABLE `feedback` ADD COLUMN IF NOT EXISTS `semester` int(11) NULL AFTER `year_level`;
ALTER TABLE `feedback` MODIFY COLUMN `unit_id` int(11) NULL;

-- --------------------------------------------------------
-- weekly_aggregates: course_code column for course-level aggregates
-- --------------------------------------------------------

ALTER TABLE `weekly_aggregates` ADD COLUMN IF NOT EXISTS `course_code` varchar(30) NULL AFTER `unit_id`;


-- --------------------------------------------------------
-- feedback.course_code -> curriculum.course_code foreign key
-- Old NULL/unknown course_code values are allowed (ON DELETE SET NULL).
-- --------------------------------------------------------

ALTER TABLE `feedback`
  ADD CONSTRAINT `fk_feedback_curriculum`
  FOREIGN KEY (`course_code`) REFERENCES `curriculum` (`course_code`) ON DELETE SET NULL;
