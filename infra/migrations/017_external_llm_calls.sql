-- Task 3.3 option 1: explicitly opted-in external provider calls record real charges.
-- Fixture and loopback calls remain is_simulated = true; the flag is set per call.
ALTER TABLE llm_calls DROP CONSTRAINT llm_calls_is_simulated_check;
