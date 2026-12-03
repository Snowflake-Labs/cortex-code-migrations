LET task VARCHAR :=
-- [stabilize-rewriter] SSC-EWI-SSIS0046 System::TaskName
  SYSTEM$TASK_RUNTIME_INFO('CURRENT_TASK_NAME');
