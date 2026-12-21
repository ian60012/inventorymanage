document.querySelectorAll('[data-raw-search]').forEach((root) => {
    const search = root.querySelector('[data-raw-search-input]');
    if (!search) return;

    const tools = root.querySelector('[data-raw-search-tools]');
    const summary = root.querySelector('[data-raw-search-summary]');
    const empty = root.querySelector('[data-raw-search-empty]');
    const table = root.querySelector('[data-raw-search-table]');
    const selectionError = root.querySelector('[data-raw-selection-error]');
    const normalize = (text) => text.normalize('NFKC').toLocaleLowerCase().trim();
    const rows = Array.from(root.querySelectorAll('[data-raw-search-row]'), (element) => ({
        element,
        text: normalize(element.dataset.rawSearchText),
        checkbox: element.querySelector('input[name="selected_items"]:not(:disabled)'),
    }));
    const groups = Array.from(root.querySelectorAll('[data-raw-search-group]'), (element) => ({
        element,
        rows: rows.filter((row) => element.contains(row.element)),
        details: element.querySelector('details'),
        count: element.querySelector('[data-raw-group-count]'),
        control: element.querySelector('[data-raw-search-group-control] input'),
        wasOpen: false,
    }));
    const choices = rows.filter((row) => row.checkbox);
    let searchActive = false;

    function setSummary() {
        const visible = rows.filter((row) => !row.element.hidden).length;
        const selected = choices.filter((row) => row.checkbox.checked);
        if (!groups.length) {
            summary.textContent = `显示 ${visible} / ${rows.length} 行`;
            return;
        }

        const selectedOutsideSearch = selected.filter((row) => row.element.hidden).length;
        const hiddenSelection = selectedOutsideSearch ? `，其中 ${selectedOutsideSearch} 项在搜索结果外` : '';
        summary.textContent = `显示 ${visible} 项，已选 ${selected.length} 项${hiddenSelection}`;
        if (selectionError && selected.length) selectionError.hidden = true;
    }

    function groupChoices(group) {
        return group.rows.filter((row) => row.checkbox && !row.element.hidden);
    }

    function updateGroup(group) {
        const visible = groupChoices(group);
        const selected = visible.filter((row) => row.checkbox.checked).length;
        group.control.disabled = !visible.length;
        group.control.checked = selected > 0 && selected === visible.length;
        group.control.indeterminate = selected > 0 && selected < visible.length;
    }

    function applySearch() {
        const tokens = normalize(search.value).split(/\s+/).filter(Boolean);
        rows.forEach((row) => {
            row.element.hidden = !tokens.every((token) => row.text.includes(token));
        });
        groups.forEach((group) => {
            const visible = group.rows.filter((row) => !row.element.hidden).length;
            group.element.hidden = !visible;
            group.count.textContent = `${visible} 个`;
            if (tokens.length) {
                if (!searchActive) group.wasOpen = group.details.open;
                group.details.open = Boolean(visible);
            } else if (searchActive) {
                group.details.open = group.wasOpen;
            }
            updateGroup(group);
        });
        searchActive = tokens.length > 0;
        const hasMatches = rows.some((row) => !row.element.hidden);
        empty.hidden = hasMatches;
        if (table) table.hidden = !hasMatches;
        setSummary();
    }

    search.addEventListener('input', applySearch);
    search.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && !event.isComposing) event.preventDefault();
    });

    groups.forEach((group) => {
        group.control.parentElement.hidden = false;
        group.control.addEventListener('change', () => {
            groupChoices(group).forEach((row) => { row.checkbox.checked = group.control.checked; });
            if (group.control.checked) group.details.open = true;
            updateGroup(group);
            setSummary();
        });
        group.rows.forEach((row) => {
            row.checkbox?.addEventListener('change', () => {
                updateGroup(group);
                setSummary();
            });
        });
    });

    root.addEventListener('invalid', (event) => {
        if (event.target.closest('[data-raw-search-row]')?.hidden) {
            search.value = '';
            applySearch();
        }
    }, true);

    if (selectionError) {
        root.closest('form').addEventListener('submit', (event) => {
            if (choices.some((row) => row.checkbox.checked)) return;
            event.preventDefault();
            selectionError.hidden = false;
            search.focus();
        });
    }

    tools.hidden = false;
    applySearch();
});
