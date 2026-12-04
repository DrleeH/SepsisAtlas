import { useEffect, useState } from "react";
import { DOWNLOADS_ENABLED, Stats, api } from "../api";

function fmt(value: number | undefined) {
  if (value == null || Number.isNaN(value)) return "—";
  return value.toLocaleString("en-US");
}

function Figure({ src, alt, caption }: { src: string; alt: string; caption: string }) {
  return (
    <figure className="help-figure">
      <img src={src} alt={alt} />
      <figcaption>{caption}</figcaption>
    </figure>
  );
}

const CONTENTS = [
  ["about", "About Sepsis Atlas"],
  ["assistant", "AI Assistant"],
  ["search", "Search"],
  ["overview", "Gene overview"],
  ["literature", "Literature evidence"],
  ["differential", "Differential expression"],
  ["stimulus", "External stimulus"],
  ["perturbation", "Genetic perturbation"],
  ["prognosis", "Prognosis"],
  ["time", "Time series"],
  ["meta", "Meta-analysis"],
  ["browse", "Browse"],
  ["download", "Download"],
] as const;

export default function Help() {
  const [st, setSt] = useState<Stats | null>(null);

  useEffect(() => {
    let stop = false;
    api
      .stats()
      .then((next) => {
        if (!stop) setSt(next);
      })
      .catch(() => {});
    return () => {
      stop = true;
    };
  }, []);

  return (
    <article className="help-frame">
      <p className="kicker">Help</p>
      <h1>How to use Sepsis Atlas</h1>
      <p className="lede">
        Sepsis Atlas is a web database of human and mouse sepsis transcriptomes and the sepsis literature. This page
        explains what the database contains and how to read each module. The screenshots use TNF or IL1B as examples.
      </p>
      <nav className="help-contents" aria-label="Contents">
        {CONTENTS.map(([id, label]) => (
          <a key={id} href={`#${id}`}>
            {label}
          </a>
        ))}
      </nav>

      <h2 id="about">About Sepsis Atlas</h2>
      <p>
        The database brings together bulk mRNA studies of sepsis from the Gene Expression Omnibus. It currently holds{" "}
        {fmt(st?.n_datasets)} datasets, {fmt(st?.n_samples)} samples, and {fmt(st?.n_analyses)} analyses, covering{" "}
        {fmt(st?.n_human_datasets)} human datasets and {fmt(st?.n_mouse_datasets)} mouse datasets. miRNA and lncRNA
        tables are not included.
      </p>
      <p>
        A gene can be read in five expression modules. Differential expression compares sepsis with a control.
        External stimulus covers LPS, bacteria, and drug treatment. Genetic perturbation shows genes that rise or fall
        after knockout, knockdown, or overexpression. Prognosis relates expression to death through odds ratios and
        hazard ratios. Time series follows the change in expression across time. A separate literature module
        summarises sepsis papers and draws a regulatory network. Meta-analysis pools studies that share one contrast.
        AI Assistant answers a plain-language question from these records.
      </p>
      <p>
        Expression, stimulus, perturbation, and time series call a result significant at FDR &lt; 0.05. Prognosis uses
        P &lt; 0.05. There is no extra fold-change cutoff. A positive log fold-change means higher expression in the
        case, after the stimulus, in the perturbed group, or later in time. In prognosis, an effect above 1 means
        higher expression goes with a higher risk of death.
      </p>
      <Figure
        src="/guide/help-home.png"
        alt="Home page of Sepsis Atlas, with the database summary and a figure of the five expression modules"
        caption="The home page states the scope of the database and shows how the five expression modules are organised."
      />

      <h2 id="assistant">AI Assistant</h2>
      <p>
        AI Assistant is the page for a question in ordinary language. The question can name a gene, a tissue, a
        treatment, a dataset, or one of the five expression modules. A question in Chinese is answered in Chinese, and
        a question in English is answered in English. Enter sends the question. Shift+Enter starts a new line. A
        follow-up keeps the gene, tissue, or dataset from the previous turn, so "switch to lung" or "what is this
        dataset" stays on the same subject. The four example questions start a fresh conversation.
      </p>
      <p>
        The answer is written by AI from the local records. It is not a clinical recommendation. A ranking, such as
        which genes change most in spleen, reads the matching module and returns the genes with the largest absolute
        log fold-change at FDR &lt; 0.05. Prognosis is ordered by the model P value. When the question asks how many
        datasets show differential expression for one gene, the count is the number of datasets with FDR &lt; 0.05,
        not the number of datasets in which the gene was only measured. A question about knockout or overexpression
        names the perturbation and the datasets in which the measured gene differs.
      </p>
      <p>
        LPS amounts are read from the sample notes. A concentration in ng/mL is reported separately from a body-weight
        dose in mg/kg. A question about bacteria lists the organisms used as a challenge. LPS is lipopolysaccharide,
        not a live bacterium. A question that names the literature, or asks for the research status of one gene, uses
        the literature summary and a short list of regulatory and drug relations. That answer links to the gene's
        Literature evidence page and does not list PubMed identifiers. The same assistant also sits at the top of a
        gene page, already limited to that gene.
      </p>
      <Figure
        src="/guide/help-assistant.png"
        alt="AI Assistant page, with example questions and a box for a plain-language question"
        caption="AI Assistant. Example questions are above the box. The answer appears above the box and keeps the previous gene, tissue, or dataset for a follow-up."
      />

      <h2 id="search">Search</h2>
      <p>
        Search is the way in. Choose All modules and enter a gene symbol, or open one module directly. Official
        symbols and former names both work: TNF-alpha, TNFA, and Tnfa resolve to TNF. A human symbol is matched to
        human contrasts, and a mouse symbol to mouse contrasts.
      </p>
      <p>
        The all-module table reports the current human symbol, the mouse symbol when the two genes are a one-to-one
        ortholog, former names, the number of sepsis papers, and the number of significant datasets in each expression
        module. Paper counts and dataset counts are not added across modules, because the same study can appear in
        more than one place. Click a symbol to open the gene overview.
      </p>
      <Figure
        src="/guide/help-search.png"
        alt="All-module search for TNF, showing former names, paper count, and significant datasets in each module"
        caption="Searching TNF across all modules. Former names are listed, and each column counts significant datasets rather than every contrast."
      />

      <h2 id="overview">Gene overview</h2>
      <p>
        The gene page is a single view of one gene. Literature evidence is on the first row: a short summary on the
        left and the regulatory network on the right. Differential expression follows, with a written count of datasets
        and a volcano plot.         The four remaining modules sit in two rows. Details opens the full module page, including
        the complete table{DOWNLOADS_ENABLED ? " and a CSV download" : ""}.
      </p>
      <Figure
        src="/guide/help-overview.png"
        alt="Top of the TNF gene overview, with the literature summary, regulatory network, and the start of differential expression"
        caption="Top of the TNF gene page. The summary states what the gene is and what the sepsis literature reports. The network places drugs above the gene, upstream genes to the left, and downstream genes to the right."
      />
      <Figure
        src="/guide/help-overview-modules.png"
        alt="Four overview charts for TNF: external stimulus, genetic perturbation, prognosis, and time series"
        caption="The other four modules on the same page. Charts in a row share the same height. Red marks higher expression or higher risk. Blue marks lower expression or lower risk."
      />

      <h2 id="literature">Literature evidence</h2>
      <p>
        Literature evidence is built from sepsis-related PubMed records. Relations with confidence from 0.92 to 1.0
        were kept. They are classed as gene expression, gene–drug, gene–gene, gene effect, and gene–pathway. The same
        papers supply a two-paragraph summary for each gene: the first paragraph is the gene’s established function,
        and the second is what has been reported in sepsis. The summary does not invent drugs, pathways, or numbers
        beyond those records.
      </p>
      <p>
        The network shows up to five drugs, five upstream genes, and five downstream genes, chosen by the number of
        supporting papers. Each gene and each drug is its own node. A red line means up-regulation or activation, a
        blue line means inhibition, and a grey line is another relation. Two arrows mean the pair regulates each other.
      </p>
      <p>
        The evidence table lists every kept statement for the gene. Columns are PubMed identifier, source, relation,
        target, term, confidence, and a short quotation. The quotation is truncated in the cell. Rest the pointer on it
        to read the full sentence. Filters sit under the column names, and the table is paged.
      </p>
      <Figure
        src="/guide/help-literature.png"
        alt="Literature evidence page for TNF, with the written summary and the regulatory network"
        caption="Literature page for TNF. The summary is above the network. The corner count is the number of genes and drugs drawn, not the size of the whole literature collection."
      />
      <Figure
        src="/guide/help-literature-table.png"
        alt="Evidence table for TNF, with PubMed identifiers, relations, terms, confidence, and short quotations"
        caption="The evidence table. Gene-Expression rows describe where the gene rises or falls. Gene-Effect rows describe a reported action, such as worsening necrosis. Confidence here is 1.0 because only high-confidence statements are stored."
      />

      <h2 id="differential">Differential expression</h2>
      <p>
        Differential expression is the case–control comparison: sepsis, septic shock, or a related case group against
        its control. Each row of the table is one contrast from one dataset. Human and mouse results stay on separate
        rows. FDR &lt; 0.05 is significant. Positive log fold-change means higher expression in the case.
      </p>
      <p>
        The page opens with a written summary and a volcano plot. Red points are higher in the case and blue points are
        lower. Below that, human results are counted by sample, such as whole blood or PBMC, and by cell type. The
        mouse panel is an anatomogram: a filled organ differs at FDR &lt; 0.05, red for up, blue for down, and purple
        when both occur. An outline alone means that organ has no significant contrast for this gene.
      </p>
      <p>
        The table under the plots lists every contrast, including those that are not significant. Hover the note to
        read the full case and control labels, the sample sizes, and the source grouping.
        {DOWNLOADS_ENABLED ? " Download saves the gene table for this module as CSV." : ""}
      </p>
      <Figure
        src="/guide/help-differential.png"
        alt="Differential expression page for TNF, with the summary, volcano plot, human sample bars, cell bars, and mouse anatomogram"
        caption="Differential expression for TNF. The volcano uses FDR on the x-axis. The bars count significant human datasets. The mouse diagram colours organs that differ between case and control."
      />

      <h2 id="stimulus">External stimulus</h2>
      <p>
        External stimulus collects experimental challenges rather than clinical case–control contrasts. A stimulus can
        be LPS, a bacterium, a drug, or another treatment. Each row is one stimulus contrast. FDR &lt; 0.05 is
        significant, and a positive log fold-change means higher expression after the stimulus.
      </p>
      <p>
        The summary names the stimuli in which the gene is higher and those in which it is lower, with the number of
        datasets. The plot puts one stimulus on each row. Red points are high and blue points are low. Several points
        on one row are several contrasts for that stimulus. Click a stimulus name to filter the table. Sample class,
        sample, and cell type come from the annotation of the dataset.
      </p>
      <Figure
        src="/guide/help-stimulus.png"
        alt="External stimulus page for TNF, with a written summary, a log fold-change plot, and the start of the contrast table"
        caption="External stimulus for TNF. Most stimuli increase TNF. Dexamethasone is the exception and appears on both sides because different contrasts do not agree. The table can be filtered by log fold-change, P, and FDR."
      />

      <h2 id="perturbation">Genetic perturbation</h2>
      <p>
        Genetic perturbation covers knockout, knockdown, overexpression, and other genotype contrasts. The perturbed
        gene is not necessarily the gene you searched. Searching TNF asks how TNF expression changes when some other
        gene is knocked out or overexpressed. Each row is one perturbation contrast. FDR &lt; 0.05 is significant, and
        a positive log fold-change means higher expression in the perturbed group.
      </p>
      <p>
        The plot shows the five highest and five lowest significant contrasts, so a gene with many perturbations is
        not drawn as an unreadable list. The table keeps every contrast. Click a label to highlight that perturbation
        and filter the table.
      </p>
      <Figure
        src="/guide/help-perturbation.png"
        alt="Genetic perturbation page for TNF, with the five highest and five lowest knockout or knockdown contrasts"
        caption="Genetic perturbation for TNF. Red bars are higher expression in the perturbed group and blue bars are lower. The plot is limited to the extremes. The table below has the full set of contrasts."
      />

      <h2 id="prognosis">Prognosis</h2>
      <p>
        Prognosis fits two kinds of model for death. A logistic model reports an odds ratio. A Cox model reports a
        hazard ratio. The forest is on a log scale, and the line at 1 means no association. A circle is an odds ratio
        and a diamond is a hazard ratio. P &lt; 0.05 marks a model. An effect above 1, drawn in red, means higher
        expression with higher risk. An effect below 1, drawn in blue, means lower risk.
      </p>
      <p>
        The forest shows models that reach P &lt; 0.05. The table keeps every fitted model, including those that are
        not significant, together with the confidence interval, P, FDR, and a note that names the sample and the
        model. FDR is reported but the significance call for this module is the model P value.
      </p>
      <Figure
        src="/guide/help-prognosis.png"
        alt="Prognosis page for TNF, with a forest plot of odds ratios below 1 and the model table"
        caption="Prognosis for TNF. The four significant models sit below 1, so higher TNF expression goes with lower risk in those cohorts. The table also lists models that do not reach P < 0.05."
      />

      <h2 id="time">Time series</h2>
      <p>
        Time series follows expression across a longitudinal experiment. Each line starts at log fold-change 0 and
        ends at the fitted time-trend log fold-change. Dots mark the sampled times. A red line rises over time and a
        blue line falls. FDR &lt; 0.05 marks a series. Dataset identifiers under the plot filter the table.
      </p>
      <p>
        Two further contrasts are drawn when the study has more than one group. Time × group keeps the reference
        course flat and draws the other group’s extra change: a rising red wedge is a faster rise, and a falling blue
        wedge is a faster fall. Group difference places the two groups on a log fold-change scale, with an open circle
        for the reference and a filled circle for the other group. The tables keep every contrast, including those
        that are not significant.
      </p>
      <Figure
        src="/guide/help-time.png"
        alt="Time series page for TNF, with rising and falling lines from the start to the end of each series"
        caption="Time trend for TNF. Lines that end above zero increase across the series. Lines that end below zero decrease. The table gives the sample, the series label, and the exact log fold-change."
      />
      <Figure
        src="/guide/help-time-groups.png"
        alt="Two-group time-series plots for TNF, comparing a reference course with another group"
        caption="Two-group time series. The left plot is the extra change of one group relative to a flat reference. The right plot is the group difference on the log fold-change scale. The table labels each row as Time × group or Group."
      />

      <h2 id="meta">Meta-analysis</h2>
      <p>
        Meta-analysis pools datasets that share one contrast. Choose an analysis module, then a treatment and a
        contrast. Species and sample can stay on All, which keeps every dataset under that contrast, or they can be
        narrowed. A pool needs at least three datasets. Studies that do not share the contrast are not added in. Log
        fold-change, odds ratio, and hazard ratio are never mixed in one analysis.
      </p>
      <p>
        Effects are combined with the DerSimonian–Laird random-effects model. One contrast is taken from each dataset.
        The result is a forest plot and a summary line: the combined effect, its 95% confidence interval, P, FDR, the
        number of studies, and I². The conclusion names the direction, for example higher in sepsis, rather than a
        fixed sentence. Standard errors come from the confidence interval when the study reports one, and otherwise
        from the two-sided P value.
      </p>
      <Figure
        src="/guide/help-meta.png"
        alt="Meta-analysis of IL1B for clinical sepsis versus control, with the combined log fold-change and a forest plot"
        caption="Meta-analysis of IL1B in clinical sepsis versus control. The selection has 64 datasets and is ready to run. The combined log fold-change is positive and significant. Grey points in the forest are studies that are not themselves significant."
      />

      <h2 id="browse">Browse</h2>
      <p>
        Browse finds a cohort rather than a gene. Filters follow the annotation: module, species, sample class, and
        sample. An accession box accepts a GEO series identifier. Each card is one dataset in one module and shows the
        species, the sample, and how many analyses it contains. GEO opens the series at NCBI. Open the card to see
        the contrasts stored for it.
      </p>
      <Figure
        src="/guide/help-browse.png"
        alt="Browse page with module, species, and sample filters, and cards for individual GEO datasets"
        caption="Browse. The count above the cards is the number of dataset–module pairs that match the filters, not the number of unique GEO series."
      />

      <h2 id="download">Download</h2>
      {DOWNLOADS_ENABLED ? (
        <>
          <p>
            Download lists every analysis that can be saved as a file. Catalog CSV is the metadata table: dataset, module,
            contrast, and result type. Each row also has its own CSV, which is the full gene table behind that analysis,
            not only the significant genes. The module menu and the text filter narrow the list. The page shows the first
            matching rows; the catalog file contains the rest.
          </p>
          <p>
            A gene page and a module page also offer a smaller download limited to the gene you are viewing. Those files
            follow the filters on screen. The files on this page do not.
          </p>
          <Figure
            src="/guide/help-download.png"
            alt="Download page listing analyses with dataset, module, contrast, result kind, and a download link"
            caption="Download. Catalog CSV exports the index. Download on a row exports every gene in that analysis."
          />
        </>
      ) : (
        <p>Downloads are temporarily closed.</p>
      )}
    </article>
  );
}
