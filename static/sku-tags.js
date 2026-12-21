(() => {
    const form = document.querySelector('#sku-tag-members-form');
    const search = document.querySelector('#sku-tag-search');
    if (!form || !search) return;
    const tag = form.querySelector('#sku-tag-filter');

    const rows = Array.from(form.querySelectorAll('.sku-tag-product'), element => ({
        element,
        checkbox: element.querySelector('input[type="checkbox"]'),
        text: element.textContent.normalize('NFKC').toLocaleLowerCase(),
    }));
    const empty = form.querySelector('.sku-tag-no-results');
    const selected = form.querySelector('#sku-tag-selection');
    const bulk = form.querySelector('.sku-tag-bulk');

    function showSelection() {
        selected.textContent = `已选 ${rows.filter(({checkbox}) => checkbox.checked).length} 个 SKU`;
    }

    function filterRows() {
        const words = search.value.normalize('NFKC').trim().toLocaleLowerCase().split(/\s+/u);
        rows.forEach(row => {
            row.element.hidden = !words.every(word => row.text.includes(word))
                || Boolean(tag.value && !row.element.dataset.skuTags.split(' ').includes(tag.value));
        });
        empty.hidden = rows.some(({element}) => !element.hidden);
    }

    search.addEventListener('input', event => {
        if (!event.isComposing) filterRows();
    });
    search.addEventListener('compositionend', filterRows);
    search.addEventListener('keydown', event => {
        if (event.key === 'Enter' && !event.isComposing) event.preventDefault();
    });
    tag.addEventListener('change', filterRows);

    form.addEventListener('change', showSelection);
    bulk.addEventListener('click', event => {
        const button = event.target.closest('button[data-set-visible]');
        if (!button) return;
        rows.forEach(({element, checkbox}) => {
            if (!element.hidden) checkbox.checked = button.dataset.setVisible === 'true';
        });
        showSelection();
    });

    form.querySelector('.sku-tag-search').hidden = false;
    bulk.hidden = false;
    showSelection();
})();
