const priorityLabel: Record<string, string> = {
  high: 'زیاد',
  medium: 'متوسط',
  low: 'پایین',
};
const effortLabel: Record<string, string> = {
  low: 'کم',
  medium: 'متوسط',
  high: 'زیاد',
};

export function buildAuditMarkdown(a: any, r: any) {
  const items = Array.isArray(r?.opportunities) ? r.opportunities : [];
  const priorityRank: Record<string, number> = { high: 0, medium: 1, low: 2 };
  const sortedItems = [...items].sort((a: any, b: any) => (priorityRank[a.priority] ?? 3) - (priorityRank[b.priority] ?? 3));
  const mainItems = sortedItems.slice(0, 5);
  const optional = sortedItems.slice(5, 8);
  const crawlData = a?.result?.crawl;
  const pages = crawlData ? (crawlData.pages_inspected ?? 0) : 1;
  const out = [
    '# گزارش بررسی وب‌سایت',
    `**آدرس:** ${a?.final_url || a?.submitted_url || 'نامشخص'} · **صفحات بررسی‌شده:** ${pages}`,
    '',
    '## نظر SPECTRA',
    r?.executive_summary || 'برای این سایت هنوز جمع‌بندی قابل اتکایی ثبت نشده است.',
    '',
  ];
  const crawl = a?.result?.crawl;
  const staticRoot = a?.result?.inspection_mode === 'static_html' || a?.result?.page_data?.inspection_mode === 'static_html';
  if (staticRoot || crawl?.inspection_modes?.static_html > 0) {
    out.push(!staticRoot && crawl?.inspection_modes?.browser > 0
      ? '> بخشی از صفحات فقط از HTML عمومی بررسی شد؛ اجرای JavaScript، چیدمان موبایل و زمان‌بندی عملکرد برای آن صفحات ارزیابی نشد.'
      : '> بررسی مرورگر در این نوبت کامل نشد؛ محتوای HTML عمومی بررسی شد، اما اجرای JavaScript، اسکرین‌شات، چیدمان موبایل و زمان‌بندی عملکرد ارزیابی نشد.', '');
  } else if (a?.result?.page_data?.mobile_layout_unavailable) {
    out.push('> بررسی چیدمان موبایل در این نوبت کامل نشد؛ یافته‌های دسکتاپ همچنان در گزارش آمده‌اند.', '');
  }
  if (crawl) {
    out.push(
      '## دامنه و پوشش بررسی', '',
      `- صفحات بررسی‌شده: ${crawl.pages_inspected ?? pages}`,
      `- صفحات ناموفق: ${crawl.pages_failed ?? 0}`,
      `- پیوندهای داخلی کشف‌شده: ${crawl.internal_links_discovered ?? 0}`,
      `- پیوندهای داخلی خراب: ${(crawl.broken_links || []).length}`,
      `- سقف صفحات این نوبت: ${crawl.max_pages ?? 'نامشخص'}`,
      `- رسیدن به سقف خزش: ${crawl.crawl_limit_reached ? 'بله؛ بخشی از صفحات ممکن است بررسی نشده باشند' : 'خیر'}`,
      ...(crawl.time_budget_reached ? ['- محدودیت زمانی خزش فعال شد؛ صفحات باقی‌مانده بررسی نشدند.'] : []),
      `- URLهای واردشده به صف بررسی: ${crawl.discovered_urls_total ?? 'نامشخص'}`, '',
    );
    (crawl.pages || []).slice(0, 20).forEach((page: any) => {
      out.push(`- [${page.status === 'completed' ? 'بررسی شد' : 'ناموفق'}] ${page.title || page.url || 'صفحه بدون عنوان'} — ${page.url || ''}${page.http_status ? ` · HTTP ${page.http_status}` : ''}`);
    });
    out.push('');
  }
  const rawFindings = Array.isArray(a?.result?.findings) ? a.result.findings : [];
  const findingGroups = new Map<string, any>();
  rawFindings.forEach((item: any) => {
    const key = [item?.category || '', item?.title || '', item?.severity || ''].join('|').toLowerCase();
    const current = findingGroups.get(key);
    const url = item?.evidence?.source_url;
    if (!current) {
      const clone = { ...item, evidence: { ...(item.evidence || {}), details: { ...(item.evidence?.details || {}), affected_pages: url ? [url] : [] } } };
      findingGroups.set(key, clone);
    } else if (url && !current.evidence.details.affected_pages.includes(url)) {
      current.evidence.details.affected_pages.push(url);
    }
  });
  const groupedFindings = [...findingGroups.values()];
  if (groupedFindings.length) {
    out.push('## یافته‌های فنی مستند', '');
    groupedFindings.slice(0, 40).forEach((item: any, index: number) => {
      const evidence = item.evidence || {};
      out.push('### ' + (index + 1) + '. ' + (item.title || 'یافته فنی') + ' · ' + (item.severity || 'نامشخص'));
      if (evidence.source_url) out.push('- صفحه: ' + evidence.source_url);
      if ((evidence.details?.affected_pages || []).length > 1) out.push('- تکرار در ' + evidence.details.affected_pages.length + ' صفحه از نمونه بررسی‌شده.');
      out.push(item.description || 'شرح یافته ثبت نشده است.');
      if (item.business_impact) out.push('- اثر احتمالی: ' + item.business_impact);
      if (item.recommendation) out.push('- اقدام اصلاحی: ' + item.recommendation);
      out.push('');
    });
    if (groupedFindings.length > 40) out.push('- ' + (groupedFindings.length - 40) + ' یافته دیگر در داده خام گزارش ذخیره شده‌اند.', '');
  }
  const detailedFindings = groupedFindings.filter((item: any) => item?.evidence?.details);
  if (detailedFindings.length) {
    out.push('## شواهد دقیق یافته‌ها', '');
    detailedFindings.forEach((item: any) => {
      const details = item.evidence?.details || {};
      out.push('### ' + (item.title || 'یافته فنی'));
      if (item.evidence?.source_url) out.push('- صفحه: ' + item.evidence.source_url);
      if (details.total_affected !== undefined) out.push('- تعداد موارد: ' + details.total_affected);
      if (details.viewport_width) out.push('- عرض نمای موبایل: ' + details.viewport_width + 'px');
      (details.affected_elements || []).slice(0, 20).forEach((element: any, index: number) => {
        const label = element.text || element.aria_label || element.title || element.tag || 'عنصر بدون نام';
        const size = element.width !== undefined ? ' · ' + element.width + '×' + element.height + 'px' : '';
        out.push('  - ' + (index + 1) + '. ' + label + size + (element.href ? ' · ' + element.href : '') + (element.selector ? ' · ' + element.selector : ''));
      });
      out.push('');
    });
  }
  const snapshot = Array.isArray(r?.company_snapshot) ? r.company_snapshot.slice(0, 8) : [];
  if (snapshot.length) {
    out.push('## شناخت شرکت از محتوای عمومی سایت', '');
    snapshot.forEach((item: any) => out.push(
      `- **${item.field || 'اطلاعات شرکت'}:** ${item.claim || ''}`,
      item.supporting_quote ? `  - شاهد متنی: «${item.supporting_quote}»` : '',
      item.source_url ? `  - منبع: ${item.source_url}` : '',
    ));
    out.push('');
  }
  out.push('## مواردی که ارزش رسیدگی دارند', '');
  if (!mainItems.length) out.push('در داده‌های فعلی مشکل با اولویت بالا یا متوسط ثبت نشده است.', '');
  mainItems.forEach((x: any, i: number) => {
    out.push(
      `### ${i + 1}. ${x.title || 'مورد قابل بررسی'}`,
      `**اولویت:** ${priorityLabel[x.priority] || 'نیازمند بررسی'} · **تلاش تقریبی:** ${effortLabel[x.effort] || 'نامشخص'}`,
      '',
      x.evidence || 'شواهد تکمیلی در گزارش ثبت نشده است.',
      '',
      `**اثر تجاری:** ${x.business_implication || 'اثر تجاری این مورد هنوز مشخص نشده است.'}`,
      '',
      `**اقدام پیشنهادی:** ${x.recommended_action || 'برای تعیین اقدام دقیق، این مورد باید بازبینی شود.'}`,
      x.priority_reason ? `**دلیل اولویت:** ${x.priority_reason}` : '',
      x.confidence_reason ? `**مبنای اطمینان:** ${x.confidence_reason}` : '',
      '',
    );
  });
  if (optional.length) {
    out.push('## موارد اختیاری (اولویت پایین‌تر)', '');
    optional.forEach((x: any) => out.push(`- **${x.title || 'مورد تکمیلی'}** — ${x.priority_reason || 'در مقایسه با موارد بالا اولویت کمتری دارد.'}`));
    out.push('');
  }
  out.push(
    '## قدم بعدی',
    '',
    r?.next_step || (mainItems.length
      ? 'ابتدا مورد اولویت‌دار را بررسی و اصلاح کنید؛ سپس همان بخش را دوباره ارزیابی کنید.'
      : 'برای نتیجه دقیق‌تر، صفحات و شواهد بیشتری بررسی شوند.'),
    '',
    '> این گزارش بر پایه بررسی محدود و غیرفعال صفحات عمومی تهیه شده است؛ جایگزین تست نفوذ، ممیزی کامل دسترس‌پذیری یا Lighthouse نیست.',
  );
  const visualItems = Array.isArray(r?.visual_review) ? r.visual_review.slice(0, 5) : [];
  const visualSources = r?.visual_sources || {};
  const visualAvailable = Boolean(!staticRoot && r?.visual_review_status !== 'unavailable' && (a?.screenshot_available || a?.mobile_screenshot_available || visualSources.desktop_screenshot || visualSources.mobile_screenshot || r?.visual_review_status === 'completed' || visualItems.length));
  const staticInspection = staticRoot || (crawl?.inspection_modes?.static_html > 0 && !visualAvailable);
  const visualScope = staticInspection || r?.visual_review_status === 'unavailable' || !visualAvailable
    ? 'اسکرین‌شات یا شواهد بصری قابل استفاده در این نوبت در دسترس نبود؛ بررسی بصری انجام نشد.'
    : r?.visual_scope || 'بررسی بصری فقط بر اساس تصاویر موجود صفحه اصلی انجام شده است؛ سایر صفحات با اسکرین‌شات جداگانه بررسی نشده‌اند.';
  if (visualAvailable && typeof r?.visual_summary === 'string' && r.visual_summary.trim()) {
    out.push('**خلاصه بصری:** ' + r.visual_summary.trim(), '');
  }
  if (visualAvailable && Array.isArray(r?.visual_strengths) && r.visual_strengths.length) {
    out.push('**نقاط قوت مشاهده‌شده:**');
    r.visual_strengths.slice(0, 3).forEach((item: string) => out.push('- ' + item));
    out.push('');
  }
  out.push(
    "",
    "## بررسی بصری رابط کاربری",
    "",
    visualScope,
    "",
  );
  if (visualAvailable && visualItems.length) {
    visualItems.forEach((item: any) => {
      out.push(
        "- **" + (item.observation || "مشاهده بصری") + "**",
        item.viewport ? "  - اندازه صفحه: " + item.viewport : "",
        item.location ? "  - محل: " + item.location : "",
        item.user_impact ? "  - اثر احتمالی: " + item.user_impact : "",
        item.recommendation ? "  - پیشنهاد: " + item.recommendation : "",
        "",
      );
    });
  } else if (visualAvailable && r?.visual_review_status === "completed") {
    out.push("در تصاویر بررسی‌شده، مشکل بصری مشخصی با اطمینان کافی ثبت نشد.", "");
  }
  if (Array.isArray(r?.limitations) && r.limitations.length) {
    out.push('## محدودیت‌های این بررسی', '');
    r.limitations.slice(0, 8).forEach((item: string) => out.push('- ' + item));
    out.push('');
  }
  return out.join('\n');
}
