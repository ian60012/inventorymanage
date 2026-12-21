document.addEventListener('DOMContentLoaded', () => {
    const selector = 'select[data-product-picker]';
    const template = document.querySelector('#product-picker-template');
    if (!document.querySelector(selector) || !template) return;
    const dialog = template.content.firstElementChild.cloneNode(true);
    if (typeof dialog.showModal !== 'function') return;

    const heading = dialog.querySelector('h2');
    const search = dialog.querySelector('input[type="search"]');
    const tagField = dialog.querySelector('.product-picker-tag');
    const tags = tagField.querySelector('select');
    const status = dialog.querySelector('[role="status"]');
    const results = dialog.querySelector('.product-picker-results');
    const clear = dialog.querySelector('.product-picker-clear');
    const viewport = window.visualViewport;
    const touchInput = window.matchMedia('(pointer: coarse)');
    const enhanced = new WeakSet();
    let active;

    function fitVisibleViewport() {
        const height = viewport?.height || window.innerHeight;
        const top = viewport?.offsetTop || 0;
        // The on-screen keyboard can shrink the visual viewport without resizing the page.
        dialog.style.setProperty('--picker-viewport-height', `${height}px`);
        dialog.style.setProperty('--picker-viewport-center', `${top + height / 2}px`);
        dialog.classList.toggle('product-picker-compact', height < 440);
    }

    function normalize(text) {
        return text.normalize('NFKC').toLocaleLowerCase().trim();
    }

    function optionText(option) {
        return option.textContent.trim().replace(/\s+/gu, ' ');
    }

    function readTags(option) {
        return option.dataset.productTags ? JSON.parse(option.dataset.productTags) : [];
    }

    function selectProduct(value) {
        if (active.select.value !== value) {
            active.select.value = value;
            active.select.dispatchEvent(new Event('change', {bubbles: true}));
        }
        dialog.close();
    }

    function renderResults() {
        const words = normalize(search.value).split(/\s+/u);
        const tag = tags.value;
        const matches = active.options.filter(option =>
            (!tag || option.tags.includes(tag)) && words.every(word => option.searchText.includes(word))
        );

        status.textContent = matches.length ? `找到 ${matches.length} 项` : '没有符合条件的品项。';
        const content = document.createDocumentFragment();
        matches.forEach(option => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'product-picker-option';
            button.dataset.value = option.value;
            button.textContent = option.text;
            if (option.value === active.select.value) button.setAttribute('aria-current', 'true');
            content.appendChild(button);
        });
        results.replaceChildren(content);
        results.scrollTop = 0;
    }

    function openPicker(select, trigger, label) {
        const options = Array.from(select.options)
            .filter(option => option.value && !option.disabled)
            .map(option => {
                const text = optionText(option);
                return {value: option.value, text, searchText: normalize(text), tags: readTags(option)};
            });
        active = {select, trigger, options};

        heading.textContent = `选择${label}`;
        search.value = '';
        const tagNames = JSON.parse(select.dataset.productTagChoices || '[]');
        tags.replaceChildren(new Option('全部标签', ''), ...tagNames.map(name => new Option(name, name)));
        tagField.hidden = !tagNames.length;
        clear.hidden = !select.value || !Array.from(select.options).some(option => !option.value && !option.disabled);
        renderResults();
        search.autofocus = !touchInput.matches;
        fitVisibleViewport();
        dialog.showModal();
        (viewport || window).addEventListener('resize', fitVisibleViewport);
        viewport?.addEventListener('scroll', fitVisibleViewport);
    }

    function enhance(select) {
        if (enhanced.has(select)) return;
        if (select.classList.contains('product-picker-native')) return;
        enhanced.add(select);

        const labels = Array.from(select.labels || []);
        const label = select.getAttribute('aria-label') || labels[0]?.textContent.trim() || '产品';
        const trigger = document.createElement('button');
        trigger.type = 'button';
        trigger.className = 'product-picker-trigger';
        trigger.disabled = select.disabled;
        trigger.setAttribute('aria-haspopup', 'dialog');
        trigger.setAttribute('aria-controls', dialog.id);

        const value = document.createElement('span');
        trigger.appendChild(value);
        if (select.id && labels.length) {
            trigger.id = `${select.id}-picker`;
            labels.filter(element => element.htmlFor === select.id).forEach(element => {
                element.htmlFor = trigger.id;
            });
        }

        function syncSelection() {
            const option = select.selectedOptions[0];
            value.textContent = option?.value ? optionText(option) : option?.textContent.trim() || `请选择${label}`;
            trigger.setAttribute('aria-label', `${label}：${value.textContent}`);
            trigger.removeAttribute('aria-invalid');
            trigger.removeAttribute('aria-describedby');
            message.hidden = true;
        }

        const message = document.createElement('p');
        message.className = 'product-picker-required';
        message.id = `product-picker-validation-${++controlCount}`;
        message.textContent = `请选择${label}。`;
        message.hidden = true;
        message.setAttribute('role', 'alert');

        select.after(trigger, message);
        select.classList.add('product-picker-native');
        select.hidden = true;
        syncSelection();

        select.addEventListener('change', syncSelection);
        select.addEventListener('invalid', event => {
            event.preventDefault();
            trigger.setAttribute('aria-invalid', 'true');
            trigger.setAttribute('aria-describedby', message.id);
            message.hidden = false;
            const firstInvalid = select.form?.querySelector(':invalid');
            if (!firstInvalid || firstInvalid === select) trigger.focus();
        });
        trigger.addEventListener('click', () => openPicker(select, trigger, label));
    }

    let controlCount = 0;
    document.body.appendChild(dialog);
    document.querySelectorAll(selector).forEach(enhance);
    new MutationObserver(changes => {
        changes.forEach(({addedNodes}) => addedNodes.forEach(node => {
            if (!(node instanceof Element) || dialog.contains(node)) return;
            if (node.matches(selector)) enhance(node);
            node.querySelectorAll(selector).forEach(enhance);
        }));
    }).observe(document.body, {childList: true, subtree: true});

    search.addEventListener('input', event => {
        if (!event.isComposing) renderResults();
    });
    search.addEventListener('compositionend', renderResults);
    tags.addEventListener('change', renderResults);
    dialog.querySelector('.product-picker-close').addEventListener('click', () => dialog.close());
    clear.addEventListener('click', () => selectProduct(''));
    results.addEventListener('click', event => {
        const button = event.target.closest('button[data-value]');
        if (button) selectProduct(button.dataset.value);
    });
    search.addEventListener('keydown', event => {
        if (event.isComposing) return;
        const first = results.firstElementChild;
        if (event.key === 'ArrowDown' && first) {
            event.preventDefault();
            first.focus();
        }
        if (event.key === 'Enter' && first && results.childElementCount === 1) {
            event.preventDefault();
            first.click();
        }
    });
    results.addEventListener('keydown', event => {
        if (!event.target.matches('button[data-value]')) return;
        const next = event.key === 'ArrowDown' ? event.target.nextElementSibling
            : event.key === 'ArrowUp' ? event.target.previousElementSibling || search : null;
        if (next) {
            event.preventDefault();
            next.focus();
        }
    });
    dialog.addEventListener('close', () => {
        if (dialog.open) return;
        (viewport || window).removeEventListener('resize', fitVisibleViewport);
        viewport?.removeEventListener('scroll', fitVisibleViewport);
        active?.trigger.focus({preventScroll: true});
        active = null;
    });
});
