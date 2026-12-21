# incident report - prod api slowness and chroma db timeout

yesterday evening around 6:45 pm IST our nexusops backend started throwing 504 gateway timeout errors on the alb for like 20 mins. lots of users couldnt login or search the kb docs properly. me and the devops guy checked the cloudwatch logs right away and we seen that the ecs fargate task cpu was stuck at 99%.

why did it happen? basically someone pushed a new update to the hybrid rag retriver and it was reloading the whole chromadb index on every single chat request instead of doing it once during fastapi startup lifespan!! also the health check endpoint was fine so the alb didnt replace the container fast enough.

whats the impact:
- around 140 api requests failed between 6:45 and 7:05 pm
- token usage metrics for some sessions wasnt recorded in the logs
- no data was lost in sqlite db and no security breach happend

todo / next steps:
- revert the bad commit and redeploy the old docker image to ecr immediately
- add a unit test that checks ingest_knowledge_base is only called once at startup
- setup a cloudwatch alarm for when cpu stays above 80% for more then 3 mins
- update the runbook in kb_docs so the oncall engineer know what to do next time
- myself and the backend lead will review this postmortem with the team on friday morning