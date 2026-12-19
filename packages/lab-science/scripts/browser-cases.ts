// Local fixtures and independently executed Node replies for browser-check.py.
import { CASES } from "../tests/cases.ts";
import { runRequest } from "../src/protocol.ts";
process.stdout.write(
  JSON.stringify(
    CASES.map((request) => ({ request, reply: runRequest(request) })),
  ),
);
