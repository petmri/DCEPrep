    // Replace images that fail to load with a labelled placeholder
    document.querySelectorAll('main img').forEach(function (img) {
        function swap() {
            var box = document.createElement('div');
            box.className = 'img-missing';
            box.textContent = img.dataset.missing || ((img.alt || 'Image') + ': file not found');
            // Keep the base image, but say that its overlay is missing
            if (img.classList.contains('overlay')) {
                box.textContent = 'Overlay missing: ' + box.textContent;
                img.closest('.compare').after(box);
                img.remove();
                return;
            }
            var target = img.closest('.compare') || img;
            target.replaceWith(box);
        }
        if (img.complete && img.naturalWidth === 0) { swap(); }
        else { img.addEventListener('error', swap); }
    });

    // Highlight the sidebar link for the section in view
    var links = {};
    document.querySelectorAll('.sidebar a[href^="#"]').forEach(function (a) {
        links[a.getAttribute('href').slice(1)] = a;
    });
    var observer = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) {
            if (e.isIntersecting && links[e.target.id]) {
                Object.values(links).forEach(function (a) { a.classList.remove('active'); });
                links[e.target.id].classList.add('active');
            }
        });
    }, { rootMargin: '-10% 0px -80% 0px' });
    document.querySelectorAll('section.block[id]').forEach(function (s) { observer.observe(s); });
