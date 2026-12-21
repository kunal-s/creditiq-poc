# Cross-verification: open questions and comments from code (23 Nov 2026)

Each question is followed by what the current code already does.

---

## 1. Policy checks and cross-verification

**Question:** RBL (or any bank) policy verification doesn't seem to be included here. Are we making sure that relevant metrics needed for verification are part of cross-verification?

**Comment from code:** Not linked. Policy checks do not use cross-verification results. Of the figures policy uses, only three are cross-verified: revenue, profit before tax and existing EMIs. Net worth, borrowings, PAT, depreciation, finance costs and the working-capital figures are not.

---

## 2. Anchors, missing anchor and the flow after a failure

**Question:** We have anchors defined for each cross-verification rule, so that field in all other document types is compared with the anchor. What happens if the anchor document or field is not there? Let's make sure the anchor document is mandatory before the case goes for sanction. There should also be a fallback to another document type. For example, turnover: audited → ITR → GSTR-3B. If no anchor is available, the check should show as incomplete, never as passed. Also, what if the anchor itself is wrong and all the other documents agree with each other? Is this the flow? -> Officer can flag this out. As a next step, either RM can add comments/Justification from client - which will go to manual review or RM can upload a new document which will be used for CV. Just ensure that how we proceed till end when checks fail. It's not coming out in the document.

**Comment from code:** Partly answered.

- **Anchor:** there is no fixed anchor in code.
  - For identity checks, the majority value is treated as correct. If there is no majority, the first source listed in the rule is used. So if the anchor is wrong and the others agree, the anchor is flagged as the odd one out.
  - Turnover checks compare two documents at a time.
- **Missing document:** the check shows "incomplete", never "passed".
- **Fallback:** there is no fallback order (audited → ITR → GSTR-3B).
- **Flow after a failure:**
  - The officer can accept, dismiss or escalate to the Credit Manager, and every decision needs a comment.
  - An accepted finding goes to the query list for the borrower and to the personal-discussion questions.
  - A blocking finding stops the credit memo until it is decided.
- **Gap:** if a new document is uploaded after a decision, the finding is not reopened.

---

## 3. Tolerances

**Question:** Tolerances are defined and are always in percentage. Should there be an absolute number as well? For example, flag only when the difference is above both the % and the amount. Should it also change with loan size? And should "higher than anchor" and "lower than anchor" be treated differently?

**Comment from code:** Not handled.

- Tolerances are percentages only, with no absolute amount.
- They do not change with loan size.
- A figure higher than the other source and one lower are treated the same way.

---

## 4. Severity and next action

**Question:** What happens when the difference is more than the tolerance for some fields? Each field should have a severity level. Some can be blocking and some can be bypassed. It is mentioned for some fields in the HTML file, but let's add it for all. Severity can also depend on how big the difference is (for example, small gap = note, medium = query to borrower, large = blocking). Each mismatch should tell the loan officer what to do next, and any bypass should need a reason. The idea should be: help the loan officer make an informed decision quickly.

**Comment from code:** Mostly handled.

- Every rule already has a severity (serious, moderate or mild) and a blocking flag.
- Every rule has its own query for the borrower and its own question for the personal discussion.
- Every decision (accept, dismiss, escalate) needs a comment.
- **Gap:** severity is fixed per rule. It does not change with the size of the difference.

---

## 5. Duration of the match

**Question:** Let's decide the duration for which the match needs to run for each financial field. If it is already there, ignore this; I just couldn't figure it out in the file. Something like (maybe):

- Last 2 completed financial years whose audit and ITR are due
- The current financial year up to the last quarter (for example, Apr 2026 to Sep 2026 if we are in Nov 2026), using GST and bank, since audited figures won't be there yet

Note: audit is due by 30 Sep and ITR by 31 Oct, so in May–Oct the "last financial year" may not be available yet.

**Comment from code:** Partly handled.

- **Audited statements:** the last 3 financial years are required. The audit due date is not considered, so in May–Sep the system already expects the year that just ended.
- **ITR:** the system waits 214 days after the year ends (about 31 Oct) before expecting the return.
- **GST and bank:** the last 12 complete months. A bank statement must be at most 45 days old and a GST return at most 120 days old.
- **Current year:** GST and bank are compared over whatever months both cover (at least 3). This covers the current-year part.

---

## 6. One finding per wrong document

**Question:** If one document is wrong, it seems like the loan officer sees multiple findings — basically all fields related to that document. Say, one wrong GST figure can show up as several findings (one per pair). It would be better to show one finding that clearly says which document is the odd one out.

**Comment from code:** Partly handled.

- Identity checks already show one finding and name the document that differs.
- Turnover checks do not: each pair is a separate rule, so one wrong GST figure can give up to 4 findings.

---

## 7. Genuine differences between audited and GST turnover

**Question:** Audited turnover and GST turnover can differ for genuine reasons (exports, exempt supplies, other operating income, stock transfers between own GSTINs). Will these be adjusted automatically, or flagged and asked to the borrower?

**Comment from code:** Not adjusted automatically.

- The GST figure already includes exports and exempt supplies.
- It also includes stock transfers to the company's own GSTINs, which makes GST look higher than the audited figure.
- Other operating income is not adjusted.
- Only one GSTIN's return is used for each period, so a company with several GSTINs shows less GST turnover than it has.
- Any difference above 1% becomes a finding with a query to the borrower.

---

## 8. Revised or corrected documents

**Question:** If a revised ITR or a corrected document is uploaded again, should a big change between the original and the revised version be flagged? From process POV — is it fair to say that any correction post cross-verification failure for any fields would require loan officer to manually look at RM comments from borrower and not rely blindly on updated verdict from CV due to updated document?

**Comment from code:** Not handled, and risky today.

- The code has no concept of a "revised" document. A new copy replaces the old one only when the old one was unreadable, so both copies stay active.
- For GST, the first return uploaded is used, so a revised return uploaded later is ignored.
- There is no flag for a big change between the original and the revised version.
- A finding that was already decided is not reopened.

So yes, a manual review of corrections is needed. Today the system would not catch them.
