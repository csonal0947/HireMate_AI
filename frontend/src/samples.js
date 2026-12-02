// Demo resumes (different from the evaluation dataset).
export const SAMPLES = [
  {
    label: "GenAI engineer",
    candidate_name: "Aisha Khan",
    candidate_email: "aisha.khan@example.com",
    resume:
      "Aisha Khan - AI Engineer, 4 years.\n" +
      "- Built a customer-support copilot using LangGraph agents with tool calling and human approval steps.\n" +
      "- RAG over 30k policy documents with pgvector + OpenAI embeddings, hybrid search and re-ranking.\n" +
      "- Created LangSmith evaluation datasets and LLM-as-judge metrics; cut hallucinations by 35%.\n" +
      "- FastAPI services on AWS, Docker, PostgreSQL.\n" +
      "Education: B.Tech Computer Science, IIT Bombay.",
  },
  {
    label: "Data engineer",
    candidate_name: "Rajesh Patel",
    candidate_email: "rajesh.patel@example.com",
    resume:
      "Rajesh Patel - Data Engineer, 5 years.\n" +
      "- PySpark batch jobs on Databricks processing 2 TB/day; Delta Lake tables.\n" +
      "- Airflow orchestration for 120 DAGs, dbt models in Snowflake, Kafka streaming ingestion.\n" +
      "- Data quality checks with Great Expectations, SQL performance tuning.\n" +
      "Education: B.E. Electronics, Mumbai University.",
  },
  {
    label: "Frontend engineer",
    candidate_name: "Neha Gupta",
    candidate_email: "neha.gupta@example.com",
    resume:
      "Neha Gupta - Frontend Developer, 3 years.\n" +
      "- React + TypeScript single-page apps, Redux Toolkit, React Query, REST and GraphQL APIs.\n" +
      "- Built a reusable component library with Storybook and Tailwind CSS.\n" +
      "- Jest and React Testing Library, improved Lighthouse performance score from 62 to 94.\n" +
      "Education: BCA, Christ University.",
  },
  {
    label: "Unqualified (junk)",
    candidate_name: "Test User",
    candidate_email: "test.user@example.com",
    resume:
      "Hello I want a job. I like computers and games. I am hard working and a fast learner. " +
      "Please hire me for any position. No previous work experience. Hobbies: cricket, movies.",
  },
];
