# Build the existing services target first; all dependencies are already locked.
FROM menumotion-services:local
ENTRYPOINT ["/usr/bin/timeout", "--signal=KILL", "40", "python", "-I", "-m", "menumotion_agent.adapters.sandbox"]
