/* Transaction reporting job.
   Reads src.txn and writes work tables. */

libname src '/data';

/* Deduplicate transactions */
proc sort data=src.txn out=work.txn_dedup nodupkey;
  by acct_id txn_dt;
run;

/* Latest transaction per account */
proc sort data=src.txn out=work.txn_by_acct;
  by acct_id;
run;

data work.last_txn;
  set work.txn_by_acct;
  by acct_id;
  if last.acct_id;
run;

/* Transaction count per account */
data work.acct_counts;
  set work.txn_by_acct;
  by acct_id;
  if first.acct_id then txn_count = 0;
  txn_count = txn_count + 1;
run;

/* Running amount per account */
data work.running_amt;
  set work.txn_by_acct;
  by acct_id;
  if first.acct_id then run_amt = 0;
  run_amt + amt;
run;

/* Flag large amounts */
data work.flagged;
  retain acct_id big_flag txn_dt amt;
  set src.txn;
  if amt > 8 then big_flag = 'Y';
run;

/* Reorder columns */
data work.reordered;
  retain txn_dt acct_id amt cat;
  set src.txn;
run;

/* Previous X amount */
data work.prev_amt;
  set src.txn;
  if cat = 'X' then prev_x_amt = lag(amt);
run;

/* Amount bands */
data work.banded;
  set src.txn;
  if amt < 5 then size_band = 'LOW';
  else size_band = 'MEDIUM';
run;

/* Random sample flag */
data work.sampled;
  set src.txn;
  r = ranuni(42);
  sample_flag = (r < 0.5);
run;

/* Pair dedup rows with latest amounts */
data work.paired;
  merge work.txn_dedup work.last_txn(keep=amt rename=(amt=last_amt));
run;

/* Macro variables */
proc sql noprint;
  select max(txn_dt) into :max_dt from src.txn;
  select cat into :first_cat from src.txn where acct_id = 'B';
quit;
%put &max_dt &first_cat;
