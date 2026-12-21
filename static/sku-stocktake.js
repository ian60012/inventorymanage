function normalizeSkuSearch(value) {
    return value.normalize('NFKC').toLowerCase();
}

document.querySelectorAll('[data-sku-stocktake]').forEach((root) => {
    const rows = Array.from(root.querySelectorAll('[data-sku-row]'));
    if (!rows.length) return;

    const filter = root.querySelector('[data-sku-filter]');
    const locationFilter = root.querySelector('[data-sku-location-filter]');
    const search = root.querySelector('[data-sku-search]');
    const selectAll = root.querySelector('[data-sku-select-all]');
    const summary = root.querySelector('[data-sku-summary]');
    const empty = root.querySelector('[data-sku-empty]');
    const table = root.querySelector('[data-sku-table]');
    const groups = Array.from(root.querySelectorAll('[data-sku-group]'), (element) => ({
        element,
        rows: Array.from(element.querySelectorAll('[data-sku-row]')),
        control: element.querySelector('[data-sku-select-group]'),
        details: element.querySelector('details'),
        count: element.querySelector('[data-sku-group-count]'),
    }));

    const choices = new Map();
    const searchableText = new Map();
    rows.forEach((row) => {
        const choice = row.querySelector('input[name="selected_items"]:not(:disabled)');
        if (choice) choices.set(row, choice);
        searchableText.set(row, normalizeSkuSearch(row.dataset.skuSearchText ?? ''));
    });

    function visibleChoices(collection) {
        return collection.filter((row) => !row.hidden && choices.has(row)).map((row) => choices.get(row));
    }

    function updateControl(control, visible) {
        const checked = visible.filter((choice) => choice.checked).length;
        control.disabled = visible.length === 0;
        control.checked = checked > 0 && checked === visible.length;
        control.indeterminate = checked > 0 && checked < visible.length;
    }

    function updateSummary() {
        const visibleRows = rows.filter((row) => !row.hidden).length;
        if (!selectAll) {
            summary.textContent = `显示 ${visibleRows} / ${rows.length} 行`;
            return;
        }
        const visible = visibleChoices(rows);
        const selected = Array.from(choices.values()).filter((choice) => choice.checked).length;
        const selectedOutsideFilter = selected - visible.filter((choice) => choice.checked).length;
        summary.textContent = `显示 ${visibleRows} 个产品，已选 ${selected} 个`;
        if (selectedOutsideFilter) {
            summary.textContent += `（含 ${selectedOutsideFilter} 个筛选外的已选产品）`;
        }

        updateControl(selectAll, visible);
        groups.forEach((group) => updateControl(group.control, visibleChoices(group.rows)));
    }

    function applyFilter() {
        const tagId = filter?.value ?? '';
        const locationId = locationFilter?.value ?? '';
        const searchTerms = normalizeSkuSearch(search?.value ?? '').match(/\S+/g) ?? [];
        rows.forEach((row) => {
            const matchesTag = !tagId || row.dataset.skuTags.split(' ').includes(tagId);
            const matchesLocation = !locationId || row.dataset.skuLocation === locationId;
            const text = searchableText.get(row);
            const matchesSearch = searchTerms.every((term) => text.includes(term));
            row.hidden = !matchesTag || !matchesLocation || !matchesSearch;
        });
        groups.forEach((group) => {
            const count = group.rows.filter((row) => !row.hidden).length;
            group.element.hidden = count === 0;
            group.count.textContent = `${count} 个产品`;
            if ((tagId || searchTerms.length) && count) group.details.open = true;
        });
        const hasMatches = rows.some((row) => !row.hidden);
        if (empty) empty.hidden = hasMatches;
        if (table) table.hidden = !hasMatches;
        if (summary) updateSummary();
    }

    root.querySelectorAll('[data-sku-enhanced]').forEach((element) => { element.hidden = false; });
    filter?.addEventListener('change', applyFilter);
    locationFilter?.addEventListener('change', applyFilter);
    if (search) {
        let composing = false;
        search.addEventListener('compositionstart', () => { composing = true; });
        search.addEventListener('compositionend', () => {
            composing = false;
            applyFilter();
        });
        search.addEventListener('input', (event) => {
            if (!composing && !event.isComposing) applyFilter();
        });
        search.addEventListener('keydown', (event) => {
            if (event.key === 'Enter' && !composing && !event.isComposing) event.preventDefault();
        });
    }

    if (selectAll) {
        selectAll.addEventListener('change', () => {
            visibleChoices(rows).forEach((choice) => { choice.checked = selectAll.checked; });
            updateSummary();
        });
        groups.forEach((group) => {
            group.control.addEventListener('change', () => {
                visibleChoices(group.rows).forEach((choice) => { choice.checked = group.control.checked; });
                if (group.control.checked) group.details.open = true;
                updateSummary();
            });
        });
        choices.forEach((choice) => choice.addEventListener('change', updateSummary));
    }

    if (filter || locationFilter || search) {
        root.addEventListener('invalid', (event) => {
            if (event.target.closest('[data-sku-row]')?.hidden) {
                if (filter) filter.value = '';
                if (locationFilter) locationFilter.value = '';
                if (search) search.value = '';
                applyFilter();
            }
        }, true);
    }

    applyFilter();
});
