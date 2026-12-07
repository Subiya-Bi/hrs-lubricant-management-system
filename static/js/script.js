/* =====================================================================
   HRS LUBRICANTS - script.js
   Plain JavaScript (no jQuery). Each block below is independent and only
   runs if the page contains the elements it needs.

   1. Sidebar toggle (mobile)          5. Add / Edit pop-up forms
   2. Auto-hide notifications          6. New Sale bill calculator
   3. Form validation                  7. Payments + Service helpers
   4. Table search / filter, delete    8. Charts (Chart.js)
   ===================================================================== */
document.addEventListener('DOMContentLoaded', function () {
    'use strict';

    // Format a number as Indian Rupees, e.g. 1234.5 -> ₹1,234.50
    function inr(value) {
        return '₹' + Number(value || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    // Round to 2 decimals exactly like the server does (half up)
    function round2(value) {
        return Math.round((value + Number.EPSILON) * 100) / 100;
    }

    /* ---------- 1. Sidebar toggle on small screens ---------- */
    var sidebar = document.getElementById('sidebar');
    var toggle = document.getElementById('sidebarToggle');
    var backdrop = document.getElementById('sidebarBackdrop');
    if (sidebar && toggle) {
        toggle.addEventListener('click', function () { sidebar.classList.toggle('open'); });
        backdrop.addEventListener('click', function () { sidebar.classList.remove('open'); });
    }

    /* ---------- 2. Success/info notifications disappear after 5 seconds ---------- */
    document.querySelectorAll('.content .alert-success.alert-dismissible, .content .alert-info.alert-dismissible').forEach(function (alertBox) {
        setTimeout(function () { bootstrap.Alert.getOrCreateInstance(alertBox).close(); }, 5000);
    });

    /* ---------- 3. Form validation (Bootstrap style) ----------
       Any <form class="needs-validation"> is checked before it is sent. */
    document.querySelectorAll('form.needs-validation').forEach(function (form) {
        form.addEventListener('submit', function (event) {
            if (!form.checkValidity()) {
                event.preventDefault();
                event.stopPropagation();
            }
            form.classList.add('was-validated');
        });
    });

    // Show / hide password on the login page
    var togglePassword = document.getElementById('togglePassword');
    if (togglePassword) {
        togglePassword.addEventListener('click', function () {
            var input = document.getElementById('password');
            var show = input.type === 'password';
            input.type = show ? 'text' : 'password';
            togglePassword.innerHTML = show ? '<i class="bi bi-eye-slash"></i>' : '<i class="bi bi-eye"></i>';
        });
    }

    /* ---------- 4a. Table search and filter ----------
       <input class="table-search" data-target="#tableId">
       <select class="table-filter" data-target="#tableId" data-attr="category">
       A row is shown only if it matches the search text AND every filter. */
    function applyTableFilters(tableSelector) {
        var table = document.querySelector(tableSelector);
        if (!table) { return; }
        var search = document.querySelector('.table-search[data-target="' + tableSelector + '"]');
        var text = search ? search.value.trim().toLowerCase() : '';
        var filters = document.querySelectorAll('.table-filter[data-target="' + tableSelector + '"]');
        var visible = 0;
        table.querySelectorAll('tbody tr:not(.no-results)').forEach(function (row) {
            var show = !text || row.textContent.toLowerCase().indexOf(text) !== -1;
            filters.forEach(function (filter) {
                if (filter.value && row.dataset[filter.dataset.attr] !== filter.value) { show = false; }
            });
            row.classList.toggle('d-none', !show);
            if (show) { visible += 1; }
        });
        var empty = table.querySelector('tr.no-results');
        if (empty) { empty.classList.toggle('d-none', visible > 0); }
    }
    document.querySelectorAll('.table-search, .table-filter').forEach(function (control) {
        control.addEventListener('input', function () { applyTableFilters(control.dataset.target); });
        control.addEventListener('change', function () { applyTableFilters(control.dataset.target); });
    });

    /* ---------- 4b. "Are you sure?" box for every delete button ----------
       Any <form data-confirm="message"> asks before it is sent. */
    var confirmModalEl = document.getElementById('confirmModal');
    if (confirmModalEl) {
        var confirmModal = new bootstrap.Modal(confirmModalEl);
        var pendingForm = null;
        document.querySelectorAll('form[data-confirm]').forEach(function (form) {
            form.addEventListener('submit', function (event) {
                event.preventDefault();
                pendingForm = form;
                document.getElementById('confirmMessage').textContent = form.dataset.confirm;
                confirmModal.show();
            });
        });
        document.getElementById('confirmYes').addEventListener('click', function () {
            if (pendingForm) { pendingForm.submit(); }
        });
    }

    /* ---------- 5. Add / Edit pop-up forms ----------
       A button with data-form-modal="#someModal" opens that modal.
         data-mode="add" or "edit"   -> changes the title and button text
         data-action="/url"          -> where the form is sent
         data-<field name>="value"   -> fills the input with that name   */
    document.querySelectorAll('[data-form-modal]').forEach(function (button) {
        button.addEventListener('click', function () {
            var modalEl = document.querySelector(button.dataset.formModal);
            var form = modalEl.querySelector('form');
            var mode = button.dataset.mode;
            form.reset();
            form.classList.remove('was-validated');
            form.action = button.dataset.action;
            modalEl.querySelectorAll('[data-add-text]').forEach(function (el) {
                el.textContent = mode === 'edit' ? el.dataset.editText : el.dataset.addText;
            });
            // parts marked data-add-only (e.g. "amount paid now") are hidden while editing
            modalEl.querySelectorAll('[data-add-only]').forEach(function (el) {
                el.classList.toggle('d-none', mode === 'edit');
            });
            form.querySelectorAll('[name]').forEach(function (field) {
                if (field.name !== 'csrf_token' && button.dataset[field.name] !== undefined) {
                    field.value = button.dataset[field.name];
                }
            });
            var label = modalEl.querySelector('#promiseLabel');
            if (label) { label.textContent = button.dataset.label || ''; }
            bootstrap.Modal.getOrCreateInstance(modalEl).show();
        });
    });

    /* ---------- 6. New Sale: product rows and automatic totals ---------- */
    var saleForm = document.getElementById('saleForm');
    if (saleForm && window.HRS_PRODUCTS) {
        var products = window.HRS_PRODUCTS;
        var tbody = document.querySelector('#saleItems tbody');
        var saleError = document.getElementById('saleError');
        var discountInput = document.getElementById('discount_percent');
        var gstInput = document.getElementById('gst_percent');
        var paidInput = document.getElementById('amount_paid');
        var labourInput = document.getElementById('labour_charge');   // only on the service form
        var isService = !!window.HRS_SERVICE_FORM;
        var alreadyPaid = parseFloat(paidInput.dataset.alreadyPaid || '0') || 0;   // service edit page
        var currentTotal = 0;

        function findProduct(id) {
            return products.find(function (p) { return String(p.product_id) === String(id); });
        }

        function addRow(preset) {
            var row = document.createElement('tr');
            var options = '<option value="">-- Select product --</option>';
            products.forEach(function (p) {
                options += '<option value="' + p.product_id + '"></option>';
            });
            row.innerHTML =
                '<td><select class="form-select item-product" name="product_id[]" aria-label="Product">' + options + '</select></td>' +
                '<td class="item-stock text-muted">-</td>' +
                '<td><input type="number" class="form-control item-qty" name="quantity[]" value="1" min="1" step="1" aria-label="Quantity"></td>' +
                '<td class="text-end item-price">-</td>' +
                '<td class="text-end fw-semibold item-total">' + inr(0) + '</td>' +
                '<td><button type="button" class="btn btn-sm btn-outline-danger item-remove" title="Remove"><i class="bi bi-x-lg"></i></button></td>';
            // option labels are set with textContent so product names are always shown safely
            row.querySelectorAll('option').forEach(function (option) {
                var p = findProduct(option.value);
                if (p) { option.textContent = p.label; }
            });
            if (preset && preset.product_id) {
                row.querySelector('.item-product').value = preset.product_id;
                row.querySelector('.item-qty').value = preset.quantity;
            }
            tbody.appendChild(row);
            recalculate();
        }

        function recalculate() {
            var subtotal = 0;
            tbody.querySelectorAll('tr').forEach(function (row) {
                var product = findProduct(row.querySelector('.item-product').value);
                var qtyInput = row.querySelector('.item-qty');
                var qty = parseInt(qtyInput.value, 10) || 0;
                var lineTotal = 0;
                if (product) {
                    qtyInput.max = product.quantity;
                    row.querySelector('.item-stock').textContent = product.quantity;
                    row.querySelector('.item-price').textContent = inr(product.selling_price);
                    lineTotal = round2(product.selling_price * qty);
                    qtyInput.classList.toggle('is-invalid', qty < 1 || qty > product.quantity);
                } else {
                    row.querySelector('.item-stock').textContent = '-';
                    row.querySelector('.item-price').textContent = '-';
                    qtyInput.classList.remove('is-invalid');
                }
                row.querySelector('.item-total').textContent = inr(lineTotal);
                subtotal += lineTotal;
            });
            subtotal = round2(subtotal);
            var discount = round2(subtotal * (parseFloat(discountInput.value) || 0) / 100);
            var labour = labourInput ? round2(parseFloat(labourInput.value) || 0) : 0;
            var gst = round2((subtotal - discount + labour) * (parseFloat(gstInput.value) || 0) / 100);
            currentTotal = round2(subtotal - discount + labour + gst);
            var paid = (parseFloat(paidInput.value) || 0) + alreadyPaid;
            if (labourInput) { document.getElementById('sumLabour').textContent = inr(labour); }
            document.getElementById('sumSubtotal').textContent = inr(subtotal);
            document.getElementById('sumDiscount').textContent = '- ' + inr(discount);
            document.getElementById('sumGst').textContent = inr(gst);
            document.getElementById('sumTotal').textContent = inr(currentTotal);
            document.getElementById('sumBalance').textContent = inr(Math.max(currentTotal - paid, 0));
            // money left to pay -> ask for the date the customer promises to pay it
            var promiseBox = document.getElementById('promiseBox');
            if (promiseBox) {
                var owing = currentTotal > 0 && currentTotal - paid > 0.004;
                promiseBox.classList.toggle('d-none', !owing);
                document.getElementById('promised_date').required = owing;
            }
        }

        document.getElementById('addRow').addEventListener('click', function () { addRow(); });
        tbody.addEventListener('input', recalculate);
        tbody.addEventListener('change', recalculate);
        tbody.addEventListener('click', function (event) {
            var removeButton = event.target.closest('.item-remove');
            if (removeButton) {
                removeButton.closest('tr').remove();
                if (!tbody.children.length) { addRow(); }
                recalculate();
            }
        });
        [discountInput, gstInput, paidInput, labourInput].forEach(function (input) {
            if (input) { input.addEventListener('input', recalculate); }
        });
        var payFull = document.getElementById('payFull');
        if (payFull) {
            payFull.addEventListener('click', function () {
                paidInput.value = currentTotal.toFixed(2);
                recalculate();
            });
        }

        // Check the bill before sending it (the server checks everything again)
        saleForm.addEventListener('submit', function (event) {
            var problems = [];
            var chosen = 0;
            var totals = {};
            tbody.querySelectorAll('tr').forEach(function (row) {
                var product = findProduct(row.querySelector('.item-product').value);
                var qty = parseInt(row.querySelector('.item-qty').value, 10) || 0;
                if (!product) { return; }
                chosen += 1;
                totals[product.product_id] = (totals[product.product_id] || 0) + qty;
                if (qty < 1) { problems.push('Quantity for ' + product.product_name + ' must be at least 1.'); }
            });
            Object.keys(totals).forEach(function (id) {
                var product = findProduct(id);
                if (totals[id] > product.quantity) {
                    problems.push('Only ' + product.quantity + ' unit(s) of ' + product.product_name + ' are in stock.');
                }
            });
            if (!isService && !chosen) { problems.push('Select at least one product.'); }
            if (isService && !chosen && !(parseFloat(labourInput.value) > 0)) {
                problems.push('Add at least one product or a labour charge.');
            }
            var discount = parseFloat(discountInput.value) || 0;
            var gstRate = parseFloat(gstInput.value) || 0;
            if (discount < 0 || discount > 100) { problems.push('Discount must be between 0 and 100%.'); }
            if (gstRate < 0 || gstRate > 100) { problems.push('GST must be between 0 and 100%.'); }
            var paid = parseFloat(paidInput.value) || 0;
            if (paid < 0) { problems.push('Amount paid cannot be negative.'); }
            if (!alreadyPaid && paid > currentTotal + 0.001) { problems.push('Amount paid cannot be more than the total (' + inr(currentTotal) + ').'); }
            if (alreadyPaid && currentTotal + 0.001 < alreadyPaid) {
                problems.push('The new total is less than the ' + inr(alreadyPaid) + ' already paid.');
            }
            var promiseInput = document.getElementById('promised_date');
            if (promiseInput && promiseInput.required && !promiseInput.value) {
                problems.push('Enter the date the customer promises to pay the balance.');
                promiseInput.classList.add('is-invalid');
            }
            if (!saleForm.checkValidity() && !(promiseInput && promiseInput.required && !promiseInput.value)) {
                problems.push('Fill in the highlighted fields.');
            }
            if (problems.length) {
                event.preventDefault();
                event.stopImmediatePropagation();
                saleError.textContent = problems.join(' ');
                saleError.classList.remove('d-none');
            }
        });

        // start with the job's existing products (edit page) or one empty row
        var existing = window.HRS_EXISTING_ROWS || [];
        if (existing.length) { existing.forEach(function (r) { addRow(r); }); } else { addRow(); }
    }

    /* ---------- 7a. Payments: fill in the balance when an invoice is chosen ---------- */
    var paymentInvoice = document.querySelector('#paymentForm #bill');
    if (paymentInvoice) {
        var amountInput = document.getElementById('amount');
        var fillBalance = function () {
            var option = paymentInvoice.options[paymentInvoice.selectedIndex];
            var balance = option ? option.dataset.balance : '';
            if (balance) {
                amountInput.max = balance;
                amountInput.value = balance;
            } else {
                amountInput.removeAttribute('max');
                amountInput.value = '';
            }
        };
        var promiseRow = document.getElementById('paymentPromise');
        var checkRemaining = function () {
            var option = paymentInvoice.options[paymentInvoice.selectedIndex];
            var balance = option ? parseFloat(option.dataset.balance || '0') : 0;
            var amount = parseFloat(amountInput.value) || 0;
            if (promiseRow) { promiseRow.classList.toggle('d-none', !(balance && amount > 0 && amount < balance - 0.004)); }
        };
        paymentInvoice.addEventListener('change', fillBalance);
        paymentInvoice.addEventListener('change', checkRemaining);
        amountInput.addEventListener('input', checkRemaining);
        if (paymentInvoice.value) { fillBalance(); }
    }

    /* ---------- 7b. Service form helpers ---------- */
    var serviceCustomer = document.getElementById('sv_customer');
    if (serviceCustomer) {
        // choosing a registered customer fills in the name and contact number
        serviceCustomer.addEventListener('change', function () {
            var option = serviceCustomer.options[serviceCustomer.selectedIndex];
            if (option && option.value) {
                document.getElementById('sv_name').value = option.dataset.name;
                document.getElementById('sv_contact').value = option.dataset.phone;
            }
        });
        // "Set: 1 month / 3 months / 6 months" fills the next-service date from the service date
        document.querySelectorAll('[data-next-months]').forEach(function (link) {
            link.addEventListener('click', function (event) {
                event.preventDefault();
                var base = document.getElementById('sv_date').value;
                var d = base ? new Date(base + 'T00:00:00') : new Date();
                d.setMonth(d.getMonth() + parseInt(link.dataset.nextMonths, 10));
                var pad = function (n) { return String(n).padStart(2, '0'); };
                document.getElementById('sv_next').value = d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
            });
        });
    }

    /* ---------- 7c. Ask HRS (dashboard chat) ---------- */
    var askForm = document.getElementById('askForm');
    if (askForm) {
        var askLog = document.getElementById('askLog');
        var askInput = document.getElementById('askInput');
        var history = [];          // recent conversation, so follow-up questions work
        var addMsg = function (text, who) {
            var div = document.createElement('div');
            div.className = 'ask-msg ' + who;
            div.textContent = text;
            askLog.appendChild(div);
            askLog.scrollTop = askLog.scrollHeight;
            return div;
        };
        var ask = function (question) {
            question = (question || '').trim();
            if (!question) { askInput.focus(); return; }
            addMsg(question, 'me');
            var thinking = addMsg('Thinking...', 'ai thinking');
            var data = new FormData(askForm);
            data.set('question', question);
            data.set('history', JSON.stringify(history.slice(-6)));
            askInput.value = '';
            fetch(askForm.dataset.url, { method: 'POST', body: data })
                .then(function (r) { return r.json(); })
                .then(function (res) {
                    thinking.classList.remove('thinking');
                    thinking.textContent = res.answer;
                    var src = document.createElement('div');
                    src.className = 'ask-source';
                    src.textContent = res.source === 'AI' ? 'AI answer (' + (res.note || 'AI') + ')' :
                        (res.note ? res.note : 'Answered from your shop data');
                    thinking.appendChild(src);
                    history.push({ role: 'user', content: question });
                    history.push({ role: 'assistant', content: res.answer });
                    askLog.scrollTop = askLog.scrollHeight;
                })
                .catch(function () {
                    thinking.classList.remove('thinking');
                    thinking.textContent = 'Sorry, I could not get an answer. Please try again.';
                });
        };
        askForm.addEventListener('submit', function (e) { e.preventDefault(); ask(askInput.value); });
        document.querySelectorAll('.ask-chip').forEach(function (chip) {
            chip.addEventListener('click', function () { ask(chip.textContent); });
        });
    }

    /* ---------- 8. Charts (Chart.js) ----------
       Each page puts its numbers in window.HRS_CHARTS; we draw whichever
       <canvas> elements exist on the current page. */
    if (window.Chart && window.HRS_CHARTS) {
        var data = window.HRS_CHARTS;
        var BLUE = '#164E4A';      /* Promera deep teal */
        var PETROL = '#18201F';    /* charcoal */
        var AMBER = '#A8C5B5';     /* soft sage */
        var palette = ['#164E4A', '#A8C5B5', '#2f7a72', '#5b8f80', '#18201F', '#c7a35a', '#8aa79a', '#DDEBE3'];
        var charts = [];
        Chart.defaults.font.family = '"Plus Jakarta Sans", "Segoe UI", system-ui, sans-serif';
        Chart.defaults.color = '#5d6b67';

        var rupeeAxis = { beginAtZero: true, ticks: { callback: function (v) { return '₹' + Number(v).toLocaleString('en-IN'); } }, grid: { color: '#eef2f6' } };
        var rupeeTooltip = { callbacks: { label: function (ctx) { return ' ' + inr(typeof ctx.parsed === 'number' ? ctx.parsed : ctx.parsed.y); } } };

        function draw(id, config) {
            var canvas = document.getElementById(id);
            if (canvas) { charts.push(new Chart(canvas, config)); }
        }

        if (data.dashboard) {
            draw('dashboardChart', {
                type: 'bar',
                data: { labels: data.dashboard.labels, datasets: [
                    { label: 'Sales', data: data.dashboard.sales, backgroundColor: BLUE, borderRadius: 4, maxBarThickness: 26 },
                    { label: 'Services', data: data.dashboard.services, backgroundColor: AMBER, borderRadius: 4, maxBarThickness: 26 }
                ] },
                options: { maintainAspectRatio: false,
                    plugins: { legend: { position: 'top', align: 'end', labels: { boxWidth: 12, boxHeight: 12, useBorderRadius: true, borderRadius: 3 } },
                               tooltip: { callbacks: { label: function (ctx) { return ' ' + ctx.dataset.label + ': ' + inr(ctx.parsed.y); } } } },
                    scales: { y: rupeeAxis, x: { grid: { display: false } } } }
            });
        }
        if (data.monthly) {
            draw('monthlyChart', {
                type: 'bar',
                data: { labels: data.monthly.labels, datasets: [{ label: 'Revenue', data: data.monthly.values, backgroundColor: BLUE, borderRadius: 6, maxBarThickness: 46 }] },
                options: { maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: rupeeTooltip }, scales: { y: rupeeAxis, x: { grid: { display: false } } } }
            });
        }
        if (data.products) {
            draw('productChart', {
                type: 'doughnut',
                data: { labels: data.products.labels, datasets: [{ data: data.products.values, backgroundColor: palette, borderWidth: 2, borderColor: '#fff' }] },
                options: { maintainAspectRatio: false, cutout: '58%', plugins: { legend: { position: 'right', labels: { boxWidth: 12, font: { size: 11 } } }, tooltip: rupeeTooltip } }
            });
        }
        if (data.daily) {
            draw('dailyChart', {
                type: 'bar',
                data: { labels: data.daily.labels, datasets: [{ label: 'Sales', data: data.daily.values, backgroundColor: PETROL, borderRadius: 6, maxBarThickness: 40 }] },
                options: { maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: rupeeTooltip }, scales: { y: rupeeAxis, x: { grid: { display: false } } } }
            });
        }
        if (data.stock) {
            draw('stockChart', {
                type: 'bar',
                data: { labels: data.stock.labels, datasets: [{ label: 'Units in stock', data: data.stock.values, backgroundColor: data.stock.low.map(function (isLow) { return isLow ? AMBER : BLUE; }), borderRadius: 5 }] },
                options: { indexAxis: 'y', maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (ctx) { return ' ' + ctx.parsed.x + ' units' + (data.stock.low[ctx.dataIndex] ? ' (low stock)' : ''); } } } }, scales: { x: { beginAtZero: true, grid: { color: '#eef2f6' } }, y: { grid: { display: false }, ticks: { font: { size: 11 } } } } }
            });
        }

        // charts inside a hidden tab need a resize when the tab is opened
        document.querySelectorAll('[data-bs-toggle="pill"]').forEach(function (tab) {
            tab.addEventListener('shown.bs.tab', function () { charts.forEach(function (c) { c.resize(); }); });
        });
    }

    // Reports page: reopen the tab the user was on (e.g. after choosing a month)
    if (window.HRS_ACTIVE_TAB) {
        var tabButton = document.querySelector('[data-bs-target="#tab-' + window.HRS_ACTIVE_TAB + '"]');
        if (tabButton) { bootstrap.Tab.getOrCreateInstance(tabButton).show(); }
    }
});

// After a WhatsApp reminder opens in a new tab, refresh this page so the reminder count updates
document.addEventListener('submit', function (e) {
    if (e.target.matches && e.target.matches('form[data-reload-after]')) {
        setTimeout(function () { window.location.reload(); }, 1500);
    }
});
