    // "Compare with" dropdown: shows how each value on this page differs from another run
    (function () {
        var config = document.getElementById('compare').dataset;
        var select = document.getElementById('compare-select');
        var banner = document.getElementById('compare-banner');
        var statusNames = JSON.parse(config.statusNames);
        var groupNames = { included: 'Included sessions', excluded: 'Excluded sessions' };
        var runs = window.DCEPREP_REPORTS || [];
        var request = 0;

        function label(run) { return run.name + ' ' + run.date; }

        // The same names on this page and in the banner, unless this run is compared with its own other group
        Object.keys(groupNames).forEach(function (group) {
            var optgroup = document.createElement('optgroup');
            optgroup.label = groupNames[group];
            runs.forEach(function (run, i) {
                if (run.data === config.self && group === config.group) { return; }
                var option = new Option(label(run) + (run.data === config.self ? ' (this run)' : ''), i + '|' + group);
                optgroup.appendChild(option);
            });
            if (optgroup.children.length) { select.appendChild(optgroup); }
        });
        if (select.options.length === 1) {
            select.options[0].text = window.DCEPREP_REPORTS ? 'No other runs found' : 'Run list not found';
            select.disabled = true;
        }

        function clear() {
            document.querySelectorAll('.delta, .status-delta').forEach(function (e) { e.remove(); });
            banner.hidden = true;
            banner.textContent = '';
        }

        function addDelta(element, target, name) {
            var digits = Number(element.dataset.digits);
            var value = Number(element.dataset.value);
            var change = value - target;
            var shown = Math.abs(change).toFixed(digits);
            var span = document.createElement('span');
            var same = Number(shown) === 0;
            var up = change > 0;
            var percent = target ? ' (' + (up ? '+' : '−') + Math.abs(100 * change / target).toFixed(1) + '%)' : '';
            span.className = 'delta';
            if (!same && element.dataset.better) { span.className += (element.dataset.better === 'up') === up ? ' good' : ' bad'; }
            span.textContent = same ? '=' : (up ? '▲ ' : '▼ ') + shown;
            span.title = name + ': ' + target.toFixed(digits) + (same ? '' : percent);
            span.setAttribute('aria-label', same ? 'same as ' + name
                : shown + (up ? ' higher' : ' lower') + ' than ' + name);
            element.after(span);
        }

        function addStatus(row, session, name) {
            var status = session ? session.status : null;
            if (status === row.dataset.status) { return; }
            var note = document.createElement('div');
            note.className = 'status-delta';
            note.textContent = session ? statusNames[status] + ' in ' + name : 'No data in ' + name;
            row.cells[1].appendChild(note);
        }

        function text(parent, tag, content) {
            var element = document.createElement(tag);
            element.textContent = content;
            parent.appendChild(element);
            return element;
        }

        function show(run, group, data) {
            var ownRun = run.data === config.self;
            var name = ownRun ? groupNames[group].toLowerCase() : label(run);
            var statistics = data.groups[group];

            document.querySelectorAll('[data-key]').forEach(function (element) {
                var key = element.dataset.key.split('|');   // stat|column|statistic, count|status or session|entry|column
                var source = null;
                if (key[0] === 'stat') { source = statistics[key[1]]; }
                else if (!ownRun) { source = key[0] === 'count' ? data.counts : data.sessions[key[1]]; }
                var target = source ? source[key[key.length - 1]] : undefined;
                if (typeof target === 'number') { addDelta(element, target, name); }
            });

            text(banner, 'strong', 'Compared with ' + (ownRun ? 'the ' + name + ' of this run' : name + ', ' + groupNames[group].toLowerCase()));
            var notes = ' ▲ means the value here is higher, ▼ lower, = the same after rounding.'
                + ' Green and red mark better or worse, only where that is clear (AIFitness, motion and session counts).';
            if (!ownRun) {
                var rows = document.querySelectorAll('#session-rows tr[data-status]');
                var here = 0, both = 0;
                rows.forEach(function (row) {
                    var session = data.sessions[row.dataset.entry];
                    addStatus(row, session, name);
                    if (row.dataset.status === config.group) {
                        here += 1;
                        if (session && session.status === group) { both += 1; }
                    }
                });
                notes += ' ' + both + ' of the ' + here + ' sessions behind these statistics are also in that group;'
                    + ' where the sessions differ, so can the statistics. Rows in the session table compare the same session.';
            }
            text(banner, 'span', notes + ' ');
            if (run.pages[group]) {
                var link = text(banner, 'a', 'Open that report');
                link.href = config.root + '/' + run.pages[group];
            }
            banner.hidden = false;
        }

        function fail(run) {
            clear();
            text(banner, 'strong', 'Could not load ' + label(run) + '.');
            text(banner, 'span', ' Its data file may have been moved or deleted: ' + run.data);
            banner.hidden = false;
        }

        select.addEventListener('change', function () {
            clear();
            request += 1;
            if (!select.value) { return; }
            var current = request;
            var choice = select.value.split('|');
            var run = runs[Number(choice[0])];
            function done() {
                if (current !== request) { return; }        // another run was chosen while this one loaded
                var data = (window.DCEPREP_DATA || {})[run.data];
                if (data) { show(run, choice[1], data); } else { fail(run); }
            }
            if ((window.DCEPREP_DATA || {})[run.data]) { done(); return; }
            var script = document.createElement('script');
            script.src = config.root + '/' + run.data;
            script.onload = done;
            script.onerror = done;
            document.head.appendChild(script);
        });
        // Browsers may restore the old choice on reload
        select.value = '';
    })();
