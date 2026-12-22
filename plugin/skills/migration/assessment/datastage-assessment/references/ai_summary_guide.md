## AI Summary Guide (IBM DataStage to dbt in Snowflake Assessment)

Use this guide to **draft** an AI summary that gives a high-level, decision-ready overview of the IBM DataStage workload before readers dive into individual entries. The audience is data engineers and solution architects preparing a replatform to dbt projects in Snowflake.

### Conversion Target

DataStage has one conversion target, dbt; the assessment JSON records it as `summary.conversion_mode = dbt`. Use "dbt models", "dbt project", "ref()" and "Snowflake Tasks running dbt" for the targets.

### Summary Command (single source of truth)
Use this command to extract all signals in one place. It returns a text summary with:
1) Top-level counts: sequence jobs, parallel jobs, stages and activities, EWIs, FDMs
2) Analysis progress and classification counts
3) Each entry with its kind, classification and a preview of its AI analysis

Run it from the project root:

```bash
scai assessment etl summary --platform datastage
```

If the command exits non-zero, stop. Do not write the summary HTML.

### Step: Draft AI Summary (HTML)
Add this step after completing entry analysis:

1. Review the output signals (classifications, complexity, custom code, sources/targets).
2. Write a medium AI summary in HTML using the template below.
3. Save it as `<project_dir>/artifacts/assessment/etl/ai_datastage_summary.html`, beside the assessment JSON.
4. Register the summary in the assessment JSON:

```bash
scai assessment etl ai-summary --platform datastage "<project_dir>/artifacts/assessment/etl/ai_datastage_summary.html"
```

Pass the absolute path. The command records it relative to the assessment JSON.

### What to Look For
Do not state effort hours in the summary. The Effort Estimates calculator owns effort, and the report shows it on the Effort Estimates tab.

Focus on the most impactful signals from the summary command output:

**1) Workload Overview**
- Sequence job count, parallel job count, total stages and activities, entry count
- Business domains covered (e.g., maintenance, finance, operations)
- Major purposes (e.g., "incremental loads of aircraft maintenance records and XML document generation")

**2) Classification Breakdown**
- Distribution by classification: Data Transformation / Ingestion / Mixed: Ingestion + Transformation / Configuration & Control
- Calculate percentages for each classification
- Identify the dominant pattern (e.g., "60% of entries are Data Transformation")

**3) Sources and Destinations**
- **Sources:** top source systems (Oracle, DB2, Teradata, sequential files, XML, data sets)
- **Destinations:** target systems (warehouse layers, staging, generated files)
- **Classify as Internal vs External:** Internal = databases within the data platform and DataStage data sets; External = files, FTP, APIs, external databases not being migrated
- Note data movement patterns (incremental loads, history loads, staging to core)

**4) Complexity Drivers**
- **Not Supported Elements:** count and list the stage and activity types affected
- **Custom Code:** Java stages, BuildOps, BASIC routines (impact: High — requires manual rewrite)
- **Exec Commands:** shell commands in sequences (impact: High — replace with Snowflake-native steps)
- **SQL Overrides:** connector user SQL (impact: Medium — needs manual review)
- **Complex Orchestration:** sequences with loops, conditions, exception handlers, or master sequences running child sequences
- **Most Complex Entry:** name, parallel job count, key complexity factors

**5) Recommended Migration Approach**
- **Data Transformation entries:** parallel jobs → dbt models, sequence → Snowflake Tasks running dbt
- **Mixed entries:** decompose into ingestion (Snowpipe/Fivetran/Openflow) + transformation (dbt) layers
- **Ingestion entries:** replace with External stages, COPY INTO, Snowpipe, or Fivetran connectors
- **Configuration & Control:** re-architect using Snowflake Tasks, stored procedures, notification integrations

**6) Key Risks and Dependencies**
- Pick the top 4 risks based on impact (2 high-severity red, 2 medium-severity amber)
- Common risks: Java/BuildOp stages, BASIC routines, exec commands, connector SQL overrides, external databases, file-based ingestion, deep sequence nesting
- For each risk: provide a title and a short description of the impact and mitigation approach

### Writing Guidance
- **Use data from the summary command output** to populate tables with real counts and percentages
- **Keep narrative text minimal** - let structured tables and layouts carry the information
- **Use inline styles** (not CSS classes) since this is an embedded HTML snippet
- **Use the template's fixed light-theme colors.** Do not add `color-scheme` or `light-dark()`: the report background is always light, so dark-mode values render near-white text
- **Use specific numbers** - don't say "many jobs", say "14 parallel jobs"
- **Match donut chart colors** in the classification table:
  - Data Transformation: `#F59E0B` (orange)
  - Mixed: Ingestion + Transformation: `#8B5CF6` (purple)
  - Ingestion: `#29B5E8` (blue)
  - Configuration & Control: `#22C55E` (green)
  - Unclassified: `#9CA3AF` (gray)

### HTML Template (structured layout)
Use this structure with visual sections:

```html
<section id="ai-summary" class="section">
  <h2 style="font-size: 1.5rem; font-weight: 700; color: #11567F; margin-bottom: 0.5rem; padding-bottom: 0.5rem; border-bottom: 2px solid #29B5E8;">AI Summary</h2>
  <p style="color: #64748b; font-size: 0.875rem; margin-bottom: 1.5rem;">High-level, decision-ready overview of the IBM DataStage workload for data engineers and solution architects preparing a migration to dbt projects in Snowflake.</p>

  <!-- 1. Workload Overview -->
  <div style="background: #f0f9ff; border-left: 4px solid #29B5E8; border-radius: 8px; padding: 1.25rem 1.5rem; margin-bottom: 1.5rem;">
    <h3 style="font-size: 1rem; font-weight: 600; color: #11567F; margin-bottom: 0.75rem;">Workload Overview</h3>
    <p style="font-size: 0.9rem; color: #334155; line-height: 1.7; margin: 0;">
      [Short narrative paragraph with <strong>bold key numbers</strong>: sequence jobs, parallel jobs, stages and activities, and 1-2 sentences about the business domains and processes this workload covers.]
    </p>
  </div>

  <!-- 2. Classification Breakdown -->
  <h3 style="font-size: 1rem; font-weight: 600; color: #11567F; margin-bottom: 0.75rem;">Classification Breakdown</h3>
  <div style="overflow-x: auto; margin-bottom: 1.5rem;">
    <table style="width: 100%; border-collapse: collapse; font-size: 0.875rem;">
      <thead>
        <tr style="background: #f1f5f9;">
          <th style="text-align: left; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #29B5E8;">Classification</th>
          <th style="text-align: center; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #29B5E8;">Entries</th>
          <th style="text-align: center; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #29B5E8;">% of Total</th>
          <th style="text-align: left; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #29B5E8;">Snowflake Target</th>
        </tr>
      </thead>
      <tbody>
        <tr style="border-bottom: 1px solid #e2e8f0;">
          <td style="padding: 10px 14px;"><span style="display: inline-block; width: 10px; height: 10px; background: #F59E0B; border-radius: 3px; margin-right: 8px;"></span>Data Transformation</td>
          <td style="text-align: center; padding: 10px 14px; font-weight: 600;">[COUNT]</td>
          <td style="text-align: center; padding: 10px 14px;">[%]</td>
          <td style="padding: 10px 14px; color: #475569;">dbt models + Snowflake Tasks running dbt</td>
        </tr>
        <tr style="border-bottom: 1px solid #e2e8f0; background: #fafafa;">
          <td style="padding: 10px 14px;"><span style="display: inline-block; width: 10px; height: 10px; background: #8B5CF6; border-radius: 3px; margin-right: 8px;"></span>Mixed: Ingestion + Transformation</td>
          <td style="text-align: center; padding: 10px 14px; font-weight: 600;">[COUNT]</td>
          <td style="text-align: center; padding: 10px 14px;">[%]</td>
          <td style="padding: 10px 14px; color: #475569;">Snowpipe/Fivetran ingestion + dbt layers</td>
        </tr>
        <tr style="border-bottom: 1px solid #e2e8f0;">
          <td style="padding: 10px 14px;"><span style="display: inline-block; width: 10px; height: 10px; background: #29B5E8; border-radius: 3px; margin-right: 8px;"></span>Ingestion</td>
          <td style="text-align: center; padding: 10px 14px; font-weight: 600;">[COUNT]</td>
          <td style="text-align: center; padding: 10px 14px;">[%]</td>
          <td style="padding: 10px 14px; color: #475569;">External stages, COPY INTO, Snowpipe</td>
        </tr>
        <tr>
          <td style="padding: 10px 14px;"><span style="display: inline-block; width: 10px; height: 10px; background: #22C55E; border-radius: 3px; margin-right: 8px;"></span>Configuration &amp; Control</td>
          <td style="text-align: center; padding: 10px 14px; font-weight: 600;">[COUNT]</td>
          <td style="text-align: center; padding: 10px 14px;">[%]</td>
          <td style="padding: 10px 14px; color: #475569;">Snowflake Tasks, stored procedures</td>
        </tr>
      </tbody>
    </table>
  </div>

  <!-- 3. Sources & Destinations -->
  <h3 style="font-size: 1rem; font-weight: 600; color: #11567F; margin-bottom: 0.75rem;">Sources &amp; Destinations</h3>
  <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; margin-bottom: 1.5rem;">
    <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 1rem 1.25rem;">
      <h4 style="font-size: 0.85rem; font-weight: 600; color: #11567F; margin-bottom: 0.5rem; text-transform: uppercase; letter-spacing: 0.03em;">Sources</h4>
      <table style="width: 100%; border-collapse: collapse; font-size: 0.8125rem;">
        <tr style="border-bottom: 1px solid #e2e8f0;">
          <td style="padding: 6px 0; color: #334155; font-weight: 500;">[System type (Internal/External)]</td>
          <td style="padding: 6px 0; text-align: right; color: #64748b;">[Details/Schema names]</td>
        </tr>
      </table>
    </div>
    <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 1rem 1.25rem;">
      <h4 style="font-size: 0.85rem; font-weight: 600; color: #11567F; margin-bottom: 0.5rem; text-transform: uppercase; letter-spacing: 0.03em;">Destinations</h4>
      <table style="width: 100%; border-collapse: collapse; font-size: 0.8125rem;">
        <tr style="border-bottom: 1px solid #e2e8f0;">
          <td style="padding: 6px 0; color: #334155; font-weight: 500;">[System type]</td>
          <td style="padding: 6px 0; text-align: right; color: #64748b;">[Details]</td>
        </tr>
      </table>
    </div>
  </div>

  <!-- 4. Complexity Drivers -->
  <h3 style="font-size: 1rem; font-weight: 600; color: #11567F; margin-bottom: 0.75rem;">Complexity Drivers</h3>
  <div style="overflow-x: auto; margin-bottom: 1.5rem;">
    <table style="width: 100%; border-collapse: collapse; font-size: 0.875rem;">
      <thead>
        <tr style="background: #f1f5f9;">
          <th style="text-align: left; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #FF9F36;">Complexity Factor</th>
          <th style="text-align: center; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #FF9F36;">Impact</th>
          <th style="text-align: left; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #FF9F36;">Details</th>
        </tr>
      </thead>
      <tbody>
        <tr style="border-bottom: 1px solid #e2e8f0;">
          <td style="padding: 10px 14px; font-weight: 500;">Not Supported Elements</td>
          <td style="text-align: center; padding: 10px 14px;"><span style="background: #fef2f2; color: #dc2626; padding: 2px 10px; border-radius: 10px; font-weight: 600; font-size: 0.8rem;">[COUNT]</span></td>
          <td style="padding: 10px 14px; color: #475569;">[Stage and activity types affected]</td>
        </tr>
        <!-- Add rows for: Custom Code, Exec Commands, SQL Overrides, Complex Orchestration, Most Complex Entry -->
      </tbody>
    </table>
  </div>

  <!-- 5. Recommended Migration Approach -->
  <h3 style="font-size: 1rem; font-weight: 600; color: #11567F; margin-bottom: 0.75rem;">Recommended Migration Approach</h3>
  <div style="overflow-x: auto; margin-bottom: 1.5rem;">
    <table style="width: 100%; border-collapse: collapse; font-size: 0.875rem;">
      <thead>
        <tr style="background: #f1f5f9;">
          <th style="text-align: left; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #22C55E;">Classification</th>
          <th style="text-align: center; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #22C55E;">Count</th>
          <th style="text-align: left; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #22C55E;">Migration Strategy</th>
          <th style="text-align: left; padding: 10px 14px; font-weight: 600; color: #334155; border-bottom: 2px solid #22C55E;">Key Considerations</th>
        </tr>
      </thead>
      <tbody>
        <tr style="border-bottom: 1px solid #e2e8f0;">
          <td style="padding: 10px 14px; font-weight: 500;">Data Transformation</td>
          <td style="text-align: center; padding: 10px 14px; font-weight: 600;">[COUNT]</td>
          <td style="padding: 10px 14px; color: #475569;"><strong>dbt models + Snowflake Tasks</strong></td>
          <td style="padding: 10px 14px; color: #475569;">[Key considerations]</td>
        </tr>
        <!-- Add rows for Mixed, Ingestion, Configuration & Control -->
      </tbody>
    </table>
  </div>

  <!-- 6. Key Risks -->
  <h3 style="font-size: 1rem; font-weight: 600; color: #11567F; margin-bottom: 0.75rem;">Key Risks</h3>
  <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; margin-bottom: 0.5rem;">
    <div style="background: #fef2f2; border-left: 4px solid #ef4444; border-radius: 8px; padding: 1rem 1.25rem;">
      <div style="font-weight: 600; color: #991b1b; font-size: 0.9rem; margin-bottom: 0.4rem;">[Risk Title]</div>
      <div style="font-size: 0.825rem; color: #7f1d1d; line-height: 1.6;">[Short description of the risk and its impact]</div>
    </div>
    <!-- One more high-severity card, then two medium-severity cards with background #fff7ed, border #f59e0b, title #92400e, text #78350f -->
  </div>
</section>
```

### Output File
Write the summary as an HTML snippet file (not a full HTML page):

- `ai_datastage_summary.html`
