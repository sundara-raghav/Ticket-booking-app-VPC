const state = {
  movies: [],
  page: 1,
  pages: 0,
  user: null,
  csrfToken: null,
  authMode: "login",
  razorpayScriptPromise: null,
  currentMovie: null,
  currentShow: null,
  bookingId: null,
  seatSelection: new Set(),
  lockToken: null,
  toastTimeout: null,
};

const byId = (id) => document.getElementById(id);
const movieGrid = byId("movie-grid");
const toast = byId("toast");

function escapeHtml(value = "") {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function safeImageUrl(value) {
  if (typeof value !== "string" || !value) return "";
  try {
    const url = new URL(value, window.location.origin);
    return ["http:", "https:"].includes(url.protocol) ? url.href : "";
  } catch {
    return "";
  }
}

function displayError(error) {
  const messages = {
    authentication_required: "Sign in to continue.",
    seat_lock_invalid_or_expired: "That seat hold expired. Please choose your seats again.",
    seats_unavailable: "One or more seats were just taken. Please choose again.",
    show_not_available: "This showtime is no longer available.",
    booking_not_cancellable: "Only pending bookings can be cancelled.",
  };
  return messages[error.message] || error.message.replaceAll("_", " ");
}

async function request(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    if (!state.csrfToken) {
      const tokenResponse = await fetch("/csrf", { credentials: "same-origin" });
      if (!tokenResponse.ok) throw new Error("Unable to prepare a secure request.");
      state.csrfToken = (await tokenResponse.json()).csrf_token;
    }
    headers.set("X-CSRFToken", state.csrfToken);
  }
  const response = await fetch(path, {
    ...options,
    method,
    headers,
    credentials: "same-origin",
  });
  let payload = {};
  try {
    payload = await response.json();
  } catch {
    if (!response.ok) throw new Error("The server could not complete that request.");
  }
  if (!response.ok) {
    throw new Error(payload.error || `Request failed (${response.status}).`);
  }
  return payload;
}

function showToast(message, isError = false) {
  window.clearTimeout(state.toastTimeout);
  toast.textContent = message;
  toast.classList.toggle("toast-error", isError);
  toast.classList.add("visible");
  state.toastTimeout = window.setTimeout(() => toast.classList.remove("visible"), 3600);
}

function formatDate(value, options = { weekday: "short", month: "short", day: "numeric" }) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Showtime to be announced"
    : new Intl.DateTimeFormat(undefined, options).format(date);
}

function formatTime(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? ""
    : new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(date);
}

function money(value) {
  const amount = Number(value);
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(Number.isFinite(amount) ? amount : 0);
}

function movieCard(movie) {
  const poster = safeImageUrl(movie.poster_url);
  const image = poster
    ? `<img src="${escapeHtml(poster)}" alt="" loading="lazy">`
    : `<div class="poster-placeholder">${escapeHtml(movie.title)}</div>`;
  const year = movie.release_date ? String(movie.release_date).slice(0, 4) : "";
  const genres = Array.isArray(movie.genres) && movie.genres.length
    ? movie.genres.slice(0, 2).join(" · ")
    : movie.language || "Cinema";
  const status = movie.status === "UPCOMING" ? "COMING SOON" : "NOW SHOWING";
  const rating = movie.certification ? `<span class="movie-rating">${escapeHtml(movie.certification)}</span>` : "";
  return `
    <button class="movie-card" type="button" data-movie-id="${escapeHtml(movie.id)}" aria-label="View ${escapeHtml(movie.title)} showtimes">
      <span class="poster-wrap">
        ${image}
        <span class="movie-status">${status}</span>
        ${rating}
      </span>
      <span class="movie-info">
        <span class="movie-title-line">
          <span class="movie-title">${escapeHtml(movie.title)}</span>
          <span class="movie-year">${escapeHtml(year)}</span>
        </span>
        <span class="movie-meta">${escapeHtml(genres)}</span>
        <span class="movie-card-link">VIEW SHOWTIMES <span aria-hidden="true">↗</span></span>
      </span>
    </button>`;
}

async function loadMovies({ append = false } = {}) {
  const params = new URLSearchParams({
    page: String(state.page),
    per_page: "20",
    sort: byId("sort-filter").value,
  });
  const query = byId("search-input").value.trim();
  const city = byId("city-input").value.trim();
  const status = byId("status-filter").value;
  if (query) params.set("q", query);
  if (city) params.set("city", city);
  if (status) params.set("status", status);
  const label = byId("results-label");
  const empty = byId("empty-state");
  const more = byId("load-more");
  if (!append) {
    movieGrid.innerHTML = "";
    state.movies = [];
    label.textContent = "Finding your next favorite...";
  }
  more.disabled = true;
  try {
    const data = await request(`/movies?${params}`);
    state.movies = append ? [...state.movies, ...data.results] : data.results;
    state.pages = data.pages;
    movieGrid.innerHTML = state.movies.map(movieCard).join("");
    movieGrid.querySelectorAll(".poster-wrap img").forEach((image) => {
      image.addEventListener("error", () => {
        const placeholder = document.createElement("div");
        placeholder.className = "poster-placeholder";
        placeholder.textContent = image.closest(".movie-card").querySelector(".movie-title").textContent;
        image.replaceWith(placeholder);
      }, { once: true });
    });
    empty.hidden = state.movies.length > 0;
    label.textContent = `${data.total} ${data.total === 1 ? "film" : "films"} to choose from`;
    more.hidden = state.page >= data.pages || !data.pages;
  } catch (error) {
    empty.hidden = true;
    label.textContent = "We couldn’t load the movie catalog.";
    showToast(displayError(error), true);
  } finally {
    more.disabled = false;
  }
}

function renderMovieDetails(movie, shows) {
  const banner = safeImageUrl(movie.banner_url || movie.poster_url);
  const titleId = "movie-dialog-title";
  const genres = Array.isArray(movie.genres) ? movie.genres : [];
  const tags = [
    movie.release_date ? String(movie.release_date).slice(0, 4) : "",
    movie.duration_minutes ? `${movie.duration_minutes} min` : "",
    movie.certification || "",
    ...genres,
  ].filter(Boolean);
  const detail = byId("movie-detail-content");
  detail.innerHTML = `
    <section class="movie-detail-hero">
      ${banner ? `<img class="movie-detail-background" src="${escapeHtml(banner)}" alt="" loading="lazy">` : ""}
      <h2 id="${titleId}">${escapeHtml(movie.title)}</h2>
    </section>
    <div class="movie-detail-body">
      <p class="detail-kicker">${escapeHtml(movie.language || "CINEBOOK PICK")}</p>
      <div class="detail-tags">${tags.map((tag) => `<span class="detail-tag">${escapeHtml(tag)}</span>`).join("")}</div>
      <p class="detail-description">${escapeHtml(movie.description || "A new story is waiting to be discovered on the big screen.")}</p>
      <div class="showtime-heading">
        <h3>Choose a showtime</h3>
        <span>${escapeHtml(byId("city-input").value.trim() || "All cities")}</span>
      </div>
      <div class="showtime-list">${shows.length ? shows.map(showtimeCard).join("") : '<p class="empty-shows">No upcoming showtimes found. Try a different city or check back soon.</p>'}</div>
    </div>`;
  const detailBackground = detail.querySelector(".movie-detail-background");
  if (detailBackground) {
    detailBackground.addEventListener("error", () => detailBackground.remove(), { once: true });
  }
  detail.querySelectorAll("[data-show-id]").forEach((button) => {
    button.addEventListener("click", () => {
      const selectedShow = shows.find((show) => show.id === button.dataset.showId);
      if (selectedShow) openSeatPicker(selectedShow);
    });
  });
}

function showtimeCard(show) {
  const available = Number(show.available_seats) || 0;
  return `
    <article class="showtime-card">
      <div>
        <h4>${escapeHtml(show.theatre_name)} · ${escapeHtml(show.city)}</h4>
        <p>${escapeHtml(formatDate(show.starts_at))} · ${escapeHtml(formatTime(show.starts_at))} · ${escapeHtml(show.screen_name || "Screen")}<br>${available} seats available</p>
      </div>
      <button class="button button-dark" type="button" data-show-id="${escapeHtml(show.id)}" ${available < 1 ? "disabled" : ""}>Choose seats</button>
    </article>`;
}

async function openMovie(movieId) {
  try {
    const [movie, showData] = await Promise.all([
      request(`/movies/${encodeURIComponent(movieId)}`),
      request(`/shows?movie_id=${encodeURIComponent(movieId)}&city=${encodeURIComponent(byId("city-input").value.trim())}&per_page=100`),
    ]);
    state.currentMovie = movie;
    renderMovieDetails(movie, showData.results || []);
    byId("movie-dialog").showModal();
  } catch (error) {
    showToast(displayError(error), true);
  }
}

function seatGroups(seats) {
  const groups = new Map();
  seats.forEach((seat) => {
    const row = seat.row_label || "?";
    if (!groups.has(row)) groups.set(row, []);
    groups.get(row).push(seat);
  });
  return groups;
}

function renderSeatPicker(data) {
  const seats = data.seats || [];
  const groups = seatGroups(seats);
  const content = byId("seat-content");
  content.innerHTML = `
    <p class="eyebrow eyebrow-dark">THE BEST SEAT IS YOURS</p>
    <h2 id="seats-dialog-title">Pick your <em>view.</em></h2>
    <p class="seat-summary">${escapeHtml(state.currentShow.theatre_name)} · ${escapeHtml(formatDate(state.currentShow.starts_at))} at ${escapeHtml(formatTime(state.currentShow.starts_at))}</p>
    <div class="screen-indicator">SCREEN</div>
    <div class="seat-legend">
      <span class="legend-item"><span class="seat-swatch"></span> Available</span>
      <span class="legend-item"><span class="seat-swatch selected"></span> Selected</span>
      <span class="legend-item"><span class="seat-swatch unavailable"></span> Unavailable</span>
    </div>
    <div class="seat-map">${[...groups.entries()].map(([row, rowSeats]) => `
      <div class="seat-row">
        <span class="row-label">${escapeHtml(row)}</span>
        ${rowSeats.map((seat) => {
          const label = seat.seat_label || `${row}${seat.seat_number}`;
          const available = seat.status === "AVAILABLE";
          return `<button class="seat-button" type="button" data-seat-id="${escapeHtml(seat.seat_id)}" data-price="${escapeHtml(seat.price)}" aria-label="${escapeHtml(`${label}, ${seat.category}, ${available ? money(seat.price) : seat.status.toLowerCase()}`)}" ${available ? "" : "disabled"}>${escapeHtml(seat.seat_number)}</button>`;
        }).join("")}
        <span class="row-label">${escapeHtml(row)}</span>
      </div>`).join("")}</div>
    <div class="seat-actions">
      <p class="seat-total" id="seat-total">Tickets <strong>${money(0)}</strong></p>
      <button class="button button-primary" id="seat-action" type="button" disabled>Select seats</button>
    </div>`;
  content.querySelectorAll("[data-seat-id]").forEach((button) => {
    button.addEventListener("click", () => toggleSeat(button));
  });
  byId("seat-action").addEventListener("click", handleSeatAction);
}

function updateSeatSummary() {
  const total = [...state.seatSelection].reduce((sum, id) => {
    const seat = byId("seat-content").querySelector(`[data-seat-id="${CSS.escape(id)}"]`);
    return sum + (seat ? Number(seat.dataset.price) || 0 : 0);
  }, 0);
  byId("seat-total").innerHTML = `Tickets<strong>${money(total)}</strong>`;
  const action = byId("seat-action");
  if (state.lockToken) {
    action.textContent = `Pay securely · ${money(total)}`;
    action.disabled = false;
  } else {
    action.textContent = state.seatSelection.size
      ? `Hold ${state.seatSelection.size} seat${state.seatSelection.size > 1 ? "s" : ""}`
      : "Select seats";
    action.disabled = state.seatSelection.size === 0;
  }
}

function toggleSeat(button) {
  if (state.lockToken) return;
  const id = button.dataset.seatId;
  if (state.seatSelection.has(id)) {
    state.seatSelection.delete(id);
    button.classList.remove("selected");
    button.setAttribute("aria-pressed", "false");
  } else {
    if (state.seatSelection.size >= 10) {
      showToast("Choose up to 10 seats in one booking.", true);
      return;
    }
    state.seatSelection.add(id);
    button.classList.add("selected");
    button.setAttribute("aria-pressed", "true");
  }
  updateSeatSummary();
}

async function openSeatPicker(show) {
  state.currentShow = show;
  state.seatSelection = new Set();
  state.lockToken = null;
  state.bookingId = null;
  byId("movie-dialog").close();
  try {
    const data = await request(`/shows/${encodeURIComponent(show.id)}/seats`);
    renderSeatPicker(data);
    byId("seats-dialog").showModal();
  } catch (error) {
    showToast(displayError(error), true);
  }
}

async function handleSeatAction() {
  if (!state.user) {
    openAuth("login");
    showToast("Sign in to reserve your seats.");
    return;
  }
  const button = byId("seat-action");
  button.disabled = true;
  try {
    if (!state.lockToken) {
      const result = await request(`/shows/${encodeURIComponent(state.currentShow.id)}/locks`, {
        method: "POST",
        body: JSON.stringify({ seat_ids: [...state.seatSelection] }),
      });
      state.lockToken = result.lock_token;
      byId("seat-content").querySelectorAll(".seat-button").forEach((seat) => {
        if (!state.seatSelection.has(seat.dataset.seatId)) seat.disabled = true;
      });
      updateSeatSummary();
      showToast("Seats held for you. Finish your booking before the hold expires.");
      return;
    }
    if (!state.bookingId) {
      const booking = await request("/bookings", {
        method: "POST",
        body: JSON.stringify({
          show_id: state.currentShow.id,
          lock_token: state.lockToken,
        }),
      });
      state.bookingId = booking.id;
    }
    await openPaymentCheckout();
  } catch (error) {
    showToast(displayError(error), true);
    if (["seat_lock_invalid_or_expired", "seats_unavailable"].includes(error.message)) {
      state.lockToken = null;
      state.seatSelection.clear();
      window.setTimeout(() => openSeatPicker(state.currentShow), 500);
    }
  } finally {
    if (byId("seats-dialog").open) button.disabled = false;
  }
}

async function openPaymentCheckout() {
  await startPaymentCheckout(state.bookingId, state.currentMovie?.title);
}

async function startPaymentCheckout(bookingId, title) {
  await loadRazorpay();
  if (typeof window.Razorpay !== "function") {
    throw new Error("Secure checkout is unavailable. Please try again shortly.");
  }
  const order = await request(
    `/payments/bookings/${encodeURIComponent(bookingId)}/order`,
    { method: "POST", body: "{}" },
  );
  const checkout = new window.Razorpay({
    key: order.key_id,
    amount: order.amount,
    currency: order.currency,
    name: "CineBook",
    description: title || "Movie tickets",
    order_id: order.order_id,
    theme: { color: "#f1b94c" },
    handler: async (result) => {
      try {
        const verification = await request(
          `/payments/bookings/${encodeURIComponent(order.booking_id)}/verify`,
          {
            method: "POST",
            body: JSON.stringify({
              order_id: result.razorpay_order_id,
              payment_id: result.razorpay_payment_id,
              signature: result.razorpay_signature,
            }),
          },
        );
        byId("seats-dialog").close();
        if (byId("bookings-dialog").open) byId("bookings-dialog").close();
        state.lockToken = null;
        state.seatSelection.clear();
        state.bookingId = null;
        showToast(`Booking ${verification.booking.booking_code} confirmed. Enjoy the show!`);
      } catch (error) {
        showToast(displayError(error), true);
      }
    },
    modal: {
      ondismiss: () => showToast("Checkout closed. Your seats remain held until the timer expires."),
    },
  });
  checkout.on("payment.failed", (result) => {
    showToast(
      result.error?.description || "Payment was not completed. You can try again from My bookings.",
      true,
    );
  });
  checkout.open();
}

function loadRazorpay() {
  if (typeof window.Razorpay === "function") return Promise.resolve();
  if (!state.razorpayScriptPromise) {
    state.razorpayScriptPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://checkout.razorpay.com/v1/checkout.js";
      script.async = true;
      script.dataset.razorpayCheckout = "true";
      script.onload = () => {
        if (typeof window.Razorpay === "function") resolve();
        else reject(new Error("Secure checkout is unavailable. Please try again shortly."));
      };
      script.onerror = () => reject(new Error("Secure checkout is unavailable. Please try again shortly."));
      document.head.append(script);
    }).catch((error) => {
      state.razorpayScriptPromise = null;
      document.querySelector('script[data-razorpay-checkout]')?.remove();
      throw error;
    });
  }
  return state.razorpayScriptPromise;
}

function openAuth(mode = "login") {
  state.authMode = mode;
  updateAuthDialog();
  byId("auth-dialog").showModal();
}

function updateAuthDialog() {
  const registering = state.authMode === "register";
  byId("auth-title").innerHTML = registering ? "Join the <em>club.</em>" : "Welcome <em>back.</em>";
  byId("auth-intro").textContent = registering
    ? "Create your account and keep your next movie night close."
    : "Sign in to make your movie night official.";
  byId("name-field").hidden = !registering;
  byId("name-field").querySelector("input").required = registering;
  const password = byId("auth-form").elements.password;
  password.minLength = registering ? 12 : 1;
  password.autocomplete = registering ? "new-password" : "current-password";
  byId("password-hint").hidden = !registering;
  byId("auth-submit").textContent = registering ? "Create account" : "Sign in";
  byId("auth-switch").textContent = registering
    ? "Already have an account? Sign in"
    : "New to CineBook? Create an account";
  byId("auth-error").hidden = true;
}

async function loadUser() {
  try {
    state.user = await request("/auth/me");
    byId("account-button").textContent = "Sign out";
    byId("bookings-button").hidden = false;
  } catch (error) {
    if (error.message !== "authentication_required") {
      showToast("We couldn’t check your account. Some actions may be unavailable.", true);
    }
    state.user = null;
    byId("account-button").textContent = "Sign in";
    byId("bookings-button").hidden = true;
  }
}

async function submitAuth(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const values = new FormData(form);
  const errorBox = byId("auth-error");
  errorBox.hidden = true;
  const submit = byId("auth-submit");
  submit.disabled = true;
  try {
    if (state.authMode === "register") {
      const response = await request("/auth/register", {
        method: "POST",
        body: JSON.stringify({
          email: values.get("email"),
          password: values.get("password"),
          full_name: values.get("full_name"),
        }),
      });
      byId("auth-dialog").close();
      showToast(response.message || "Check your email for next steps.");
      return;
    }
    await request("/auth/login", {
      method: "POST",
      body: JSON.stringify({
        email: values.get("email"),
        password: values.get("password"),
      }),
    });
    byId("auth-dialog").close();
    form.reset();
    await loadUser();
    showToast(`Welcome${state.user?.full_name ? `, ${state.user.full_name}` : " back"}!`);
  } catch (error) {
    errorBox.textContent = displayError(error);
    errorBox.hidden = false;
  } finally {
    submit.disabled = false;
  }
}

async function logout() {
  try {
    await request("/auth/logout", { method: "POST", body: "{}" });
    state.user = null;
    byId("bookings-button").hidden = true;
    byId("account-button").textContent = "Sign in";
    showToast("You’re signed out. See you at the movies.");
  } catch (error) {
    showToast(displayError(error), true);
  }
}

function bookingCard(booking) {
  const seatNames = (booking.seats || []).map((seat) => seat.seat_label).join(", ");
  const canCancel = booking.status === "PENDING";
  const canPay = ["PENDING", "PAYMENT_PENDING"].includes(booking.status);
  return `
    <article class="booking-card">
      <div class="booking-card-top">
        <div>
          <h3>${escapeHtml(booking.movie_title)}</h3>
          <p>${escapeHtml(booking.theatre_name)} · ${escapeHtml(booking.city)}<br>${escapeHtml(formatDate(booking.starts_at))} at ${escapeHtml(formatTime(booking.starts_at))}${seatNames ? ` · Seats ${escapeHtml(seatNames)}` : ""}</p>
        </div>
        <span class="booking-status">${escapeHtml(booking.status.replaceAll("_", " "))}</span>
      </div>
      <div class="booking-card-footer">
        <strong>${money(booking.total)}</strong>
        <div class="booking-actions">
          ${canPay ? `<button class="button button-primary button-small" type="button" data-pay-booking="${escapeHtml(booking.id)}" data-movie-title="${escapeHtml(booking.movie_title)}">Pay now</button>` : ""}
          ${canCancel ? `<button class="button button-outline-dark button-small" type="button" data-cancel-booking="${escapeHtml(booking.id)}">Cancel</button>` : ""}
          ${!canPay && !canCancel ? `<span class="detail-kicker">${escapeHtml(booking.booking_code)}</span>` : ""}
        </div>
      </div>
    </article>`;
}

async function openBookings() {
  try {
    const data = await request("/bookings");
    const list = byId("booking-list");
    list.innerHTML = data.results.length
      ? data.results.map(bookingCard).join("")
      : '<p class="empty-shows">Your next movie night is waiting to be planned.</p>';
    list.querySelectorAll("[data-cancel-booking]").forEach((button) => {
      button.addEventListener("click", async () => {
        if (!window.confirm("Cancel this pending booking and release its seats?")) return;
        try {
          await request(`/bookings/${encodeURIComponent(button.dataset.cancelBooking)}/cancel`, {
            method: "POST",
            body: "{}",
          });
          list.querySelectorAll("[data-pay-booking]").forEach((button) => {
            button.addEventListener("click", async () => {
              button.disabled = true;
              try {
                await startPaymentCheckout(
                  button.dataset.payBooking,
                  button.dataset.movieTitle,
                );
              } catch (error) {
                showToast(displayError(error), true);
              } finally {
                button.disabled = false;
              }
            });
          });
          showToast("Booking cancelled. Those seats are available again.");
          await openBookings();
        } catch (error) {
          showToast(displayError(error), true);
        }
      });
    });
    if (!byId("bookings-dialog").open) byId("bookings-dialog").showModal();
  } catch (error) {
    showToast(displayError(error), true);
  }
}

byId("movie-filters").addEventListener("submit", (event) => {
  event.preventDefault();
  state.page = 1;
  void loadMovies();
});
byId("load-more").addEventListener("click", () => {
  state.page += 1;
  void loadMovies({ append: true });
});
movieGrid.addEventListener("click", (event) => {
  const card = event.target.closest("[data-movie-id]");
  if (card) void openMovie(card.dataset.movieId);
});
byId("account-button").addEventListener("click", () => {
  if (state.user) void logout();
  else openAuth("login");
});
byId("bookings-button").addEventListener("click", () => void openBookings());
byId("auth-switch").addEventListener("click", () => {
  state.authMode = state.authMode === "login" ? "register" : "login";
  updateAuthDialog();
});
byId("auth-form").addEventListener("submit", submitAuth);
document.querySelectorAll("[data-close]").forEach((button) => {
  button.addEventListener("click", () => byId(button.dataset.close).close());
});
document.querySelectorAll("dialog").forEach((dialog) => {
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
});
byId("current-year").textContent = new Date().getFullYear();

void loadMovies();
void loadUser();
