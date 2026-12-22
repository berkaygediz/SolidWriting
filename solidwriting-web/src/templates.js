/* SolidWriting Web template catalog.
 *
 * Mirrors the thirty owned starter templates shipped by the desktop Start
 * Screen so the web edition can present the same gallery even before the
 * Pyodide bridge reports its own catalog. Descriptions stay plain text.
 */
(function (global) {
  "use strict";

  const FALLBACK_TEMPLATES = [
    { id: "blank", title: "Blank Document", description: "Start from a clean page.", preview: "blank" },
    { id: "letter", title: "Business Letter", description: "Sender, recipient, and formal body.", preview: "letter" },
    {
      id: "report",
      title: "Structured Report",
      description: "Title, summary, sections, and table.",
      preview: "report",
    },
    { id: "notes", title: "Meeting Notes", description: "Agenda points and action items.", preview: "notes" },
    {
      id: "essay",
      title: "Academic Essay",
      description: "Title, abstract, sections, and references.",
      preview: "essay",
    },
    { id: "resume", title: "Resume / CV", description: "Header, summary, experience, and skills.", preview: "resume" },
    {
      id: "invoice",
      title: "Service Invoice",
      description: "Billing header, line items, and totals.",
      preview: "table",
    },
    {
      id: "proposal",
      title: "Project Proposal",
      description: "Problem scope, plan, and deliverables.",
      preview: "report",
    },
    {
      id: "cover_letter",
      title: "Cover Letter",
      description: "Role pitch and structured highlights.",
      preview: "letter",
    },
    {
      id: "syllabus",
      title: "Course Syllabus",
      description: "Schedule, grading policy, and objectives.",
      preview: "list",
    },
    { id: "handbook", title: "Team Handbook", description: "Policies, workflows, and standards.", preview: "report" },
    { id: "minutes", title: "Board Minutes", description: "Attendees, motions, votes, and tasks.", preview: "list" },
    {
      id: "press_release",
      title: "Press Release",
      description: "Headline, dateline, quote, and boilerplate.",
      preview: "letter",
    },
    { id: "memo", title: "Executive Memo", description: "To/From header and decision summary.", preview: "memo" },
    {
      id: "newsletter",
      title: "Monthly Newsletter",
      description: "Featured story, updates, and calendar.",
      preview: "columns",
    },
    {
      id: "contract",
      title: "Service Agreement",
      description: "Parties, scope clauses, and signatures.",
      preview: "letter",
    },
    {
      id: "research_paper",
      title: "Research Paper",
      description: "Abstract, methods, results table, refs.",
      preview: "essay",
    },
    {
      id: "project_plan",
      title: "Project Charter",
      description: "Milestones table, risks, and owners.",
      preview: "table",
    },
    {
      id: "product_spec",
      title: "Product Spec",
      description: "Goals, requirements matrix, and UX notes.",
      preview: "report",
    },
    { id: "changelog", title: "Release Notes", description: "Version summary, fixes, and upgrades.", preview: "list" },
    { id: "sop", title: "Standard Procedure", description: "Purpose, prerequisites, and steps.", preview: "steps" },
    {
      id: "checklist",
      title: "Launch Checklist",
      description: "Pre-flight readiness verification table.",
      preview: "table",
    },
    {
      id: "biography",
      title: "Speaker Bio",
      description: "Portrait intro, highlights, and contact.",
      preview: "profile",
    },
    {
      id: "certificate",
      title: "Award Certificate",
      description: "Centered recipient recognition layout.",
      preview: "centered",
    },
    { id: "agenda", title: "Workshop Agenda", description: "Timed sessions, speakers, and breaks.", preview: "list" },
    {
      id: "itinerary",
      title: "Travel Itinerary",
      description: "Daily schedule, flights, and stays.",
      preview: "table",
    },
    {
      id: "recipe_card",
      title: "Structured Recipe",
      description: "Prep metrics, ingredients, and steps.",
      preview: "recipe",
    },
    {
      id: "whitepaper",
      title: "Technical Whitepaper",
      description: "Thesis, architecture table, takeaways.",
      preview: "report",
    },
    {
      id: "briefing",
      title: "Policy Briefing",
      description: "Key takeaway, evidence, and options.",
      preview: "report",
    },
    {
      id: "portfolio",
      title: "Case Study",
      description: "Challenge, solution, metrics, and results.",
      preview: "case",
    },
  ];

  const KNOWN_PREVIEWS = Object.fromEntries(FALLBACK_TEMPLATES.map((tpl) => [tpl.id, tpl.preview]));

  function cloneTemplates(list) {
    return list.map((tpl) => ({ id: tpl.id, title: tpl.title, description: tpl.description, preview: tpl.preview }));
  }

  function normalizeQuery(query) {
    return String(query == null ? "" : query)
      .trim()
      .toLowerCase()
      .replace(/\s+/g, " ");
  }

  function filterTemplates(templates, query) {
    const list = Array.isArray(templates) ? templates : FALLBACK_TEMPLATES;
    const terms = normalizeQuery(query).split(" ").filter(Boolean);
    if (terms.length === 0) return cloneTemplates(list);
    return cloneTemplates(
      list.filter((tpl) => {
        const haystack = `${tpl.title || ""} ${tpl.description || ""} ${tpl.id || ""}`.toLowerCase();
        return terms.every((term) => haystack.includes(term));
      }),
    );
  }

  function homePreview(templates, query) {
    const list = Array.isArray(templates) ? templates : FALLBACK_TEMPLATES;
    if (normalizeQuery(query)) return filterTemplates(list, query);
    return cloneTemplates(list.slice(0, 15));
  }

  function normalizeCatalog(raw) {
    if (!raw) return cloneTemplates(FALLBACK_TEMPLATES);
    let entries = raw;
    if (!Array.isArray(entries) && typeof entries === "object") {
      entries = entries.templates || entries.catalog || entries.items || entries.starters || [];
    }
    if (!Array.isArray(entries)) return cloneTemplates(FALLBACK_TEMPLATES);
    const seen = new Set();
    const out = [];
    for (const entry of entries) {
      if (!entry) continue;
      let id = "";
      let title = "";
      let description = "";
      if (typeof entry === "string") {
        id = entry.trim();
        title = id;
      } else if (typeof entry === "object") {
        id = String(entry.id || entry.key || entry.template || entry.name || "").trim();
        title = String(entry.title || entry.label || entry.name || id).trim();
        description = String(entry.description || entry.summary || "").trim();
      }
      if (!id || seen.has(id)) continue;
      seen.add(id);
      const fallback = FALLBACK_TEMPLATES.find((tpl) => tpl.id === id);
      out.push({
        id,
        title: title || (fallback && fallback.title) || id,
        description: description || (fallback && fallback.description) || "",
        preview: (fallback && fallback.preview) || KNOWN_PREVIEWS[id] || "blank",
      });
    }
    // Keep known desktop entries in catalog order when the backend only
    // reports a subset; this keeps the gallery honest about local starters.
    if (out.length === 0) return cloneTemplates(FALLBACK_TEMPLATES);
    return out;
  }

  const api = {
    TEMPLATES: cloneTemplates(FALLBACK_TEMPLATES),
    FALLBACK_TEMPLATES: cloneTemplates(FALLBACK_TEMPLATES),
    filterTemplates,
    homePreview,
    normalizeCatalog,
    normalizeQuery,
  };

  global.SolidWritingTemplates = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
