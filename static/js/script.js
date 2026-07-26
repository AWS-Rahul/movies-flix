document.addEventListener("DOMContentLoaded", () => {
    const navbar = document.querySelector("[data-navbar]");
    const navToggle = document.querySelector("[data-nav-toggle]");
    const navLinks = document.querySelector("[data-nav-links]");
    const searchInput = document.querySelector("[data-search-input]");

    const updateNavbar = () => {
        if (!navbar) return;
        navbar.classList.toggle("scrolled", window.scrollY > 18);
    };

    updateNavbar();
    window.addEventListener("scroll", updateNavbar, { passive: true });

    if (navToggle && navLinks) {
        navToggle.addEventListener("click", () => {
            const isOpen = navLinks.classList.toggle("open");
            navToggle.setAttribute("aria-expanded", String(isOpen));
        });
    }

    document.querySelectorAll("[data-confirm]").forEach((form) => {
        form.addEventListener("submit", (event) => {
            const message = form.getAttribute("data-confirm") || "Are you sure?";
            if (!window.confirm(message)) {
                event.preventDefault();
            }
        });
    });

    if (searchInput) {
        let lastValue = searchInput.value.trim();
        searchInput.addEventListener("input", () => {
            const value = searchInput.value.trim();
            searchInput.classList.toggle("has-value", value.length > 0);
            lastValue = value;
        });

        searchInput.addEventListener("keydown", (event) => {
            if (event.key === "Escape" && lastValue) {
                searchInput.value = "";
                searchInput.focus();
            }
        });
    }

    const animatedCards = document.querySelectorAll("[data-animate]");
    if ("IntersectionObserver" in window) {
        const observer = new IntersectionObserver(
            (entries) => {
                entries.forEach((entry) => {
                    if (entry.isIntersecting) {
                        entry.target.classList.add("in-view");
                        observer.unobserve(entry.target);
                    }
                });
            },
            { threshold: 0.14 }
        );
        animatedCards.forEach((card) => observer.observe(card));
    } else {
        animatedCards.forEach((card) => card.classList.add("in-view"));
    }
});
