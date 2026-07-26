import secrets
from functools import wraps
from pathlib import Path
from uuid import uuid4

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import or_
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from config import Config
from models import Movie, User, db


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)

    Path(app.config["UPLOAD_IMAGE_FOLDER"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_VIDEO_FOLDER"]).mkdir(parents=True, exist_ok=True)

    register_template_helpers(app)
    register_routes(app)

    with app.app_context():
        db.create_all()
        create_default_admin()

    return app


def create_default_admin():
    admin_email = "admin@gmail.com"
    existing_admin = User.query.filter_by(email=admin_email).first()
    if existing_admin:
        if existing_admin.role != "admin":
            existing_admin.role = "admin"
            db.session.commit()
        return

    admin = User(
        username="admin",
        email=admin_email,
        password=generate_password_hash("Admin@123"),
        role="admin",
    )
    db.session.add(admin)
    db.session.commit()


def register_template_helpers(app):
    @app.context_processor
    def inject_globals():
        return {
            "current_user": get_current_user(),
            "csrf_token": get_csrf_token(),
        }


def register_routes(app):
    @app.route("/")
    def index():
        query = sanitize_text(request.args.get("q", ""), 120)
        movies_query = Movie.query.order_by(Movie.created_at.desc())

        if query:
            pattern = f"%{query}%"
            movies_query = Movie.query.filter(
                or_(
                    Movie.title.ilike(pattern),
                    Movie.description.ilike(pattern),
                    Movie.genre.ilike(pattern),
                    Movie.director.ilike(pattern),
                    Movie.cast.ilike(pattern),
                )
            ).order_by(Movie.created_at.desc())

        movies = movies_query.all()
        latest_movies = Movie.query.order_by(Movie.created_at.desc()).limit(12).all()
        top_rated = Movie.query.order_by(Movie.rating.desc(), Movie.created_at.desc()).limit(12).all()
        action_movies = movies_by_genre("action")
        scifi_movies = movies_by_genre("sci-fi")
        hero_movie = latest_movies[0] if latest_movies else None

        return render_template(
            "index.html",
            movies=movies,
            query=query,
            latest_movies=latest_movies,
            top_rated=top_rated,
            action_movies=action_movies,
            scifi_movies=scifi_movies,
            hero_movie=hero_movie,
        )

    @app.route("/about")
    def about():
        return render_template("about.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if get_current_user():
            return redirect(url_for("index"))

        if request.method == "POST":
            verify_csrf()
            username = sanitize_text(request.form.get("username", ""), 80)
            email = sanitize_text(request.form.get("email", ""), 120).lower()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            errors = validate_registration(username, email, password, confirm_password)
            if errors:
                for error in errors:
                    flash(error, "error")
                return render_template("register.html", username=username, email=email)

            user = User(
                username=username,
                email=email,
                password=generate_password_hash(password),
                role="user",
            )
            db.session.add(user)
            db.session.commit()
            flash("Account created successfully. Please log in.", "success")
            return redirect(url_for("login"))

        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if get_current_user():
            return redirect(url_for("index"))

        if request.method == "POST":
            verify_csrf()
            email = sanitize_text(request.form.get("email", ""), 120).lower()
            password = request.form.get("password", "")
            user = User.query.filter_by(email=email).first()

            if user and check_password_hash(user.password, password):
                session.clear()
                session.permanent = True
                session["user_id"] = user.id
                session["csrf_token"] = secrets.token_urlsafe(32)
                flash(f"Welcome back, {user.username}.", "success")
                return redirect(url_for("index"))

            flash("Invalid email or password.", "error")
            return render_template("login.html", email=email)

        return render_template("login.html")

    @app.route("/logout")
    @login_required
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.route("/upload", methods=["GET", "POST"])
    @admin_required
    def upload():
        if request.method == "POST":
            verify_csrf()
            movie_data, errors = read_movie_form()
            poster_file = request.files.get("poster")
            video_file = request.files.get("video")

            if not poster_file or poster_file.filename == "":
                errors.append("Poster image is required.")
            if not video_file or video_file.filename == "":
                errors.append("Movie video file is required.")

            poster_filename = None
            video_filename = None

            if poster_file and poster_file.filename:
                poster_filename, poster_error = save_upload(
                    poster_file,
                    app.config["UPLOAD_IMAGE_FOLDER"],
                    app.config["ALLOWED_IMAGE_EXTENSIONS"],
                )
                if poster_error:
                    errors.append(poster_error)

            if video_file and video_file.filename:
                video_filename, video_error = save_upload(
                    video_file,
                    app.config["UPLOAD_VIDEO_FOLDER"],
                    app.config["ALLOWED_VIDEO_EXTENSIONS"],
                )
                if video_error:
                    errors.append(video_error)

            if errors:
                for error in errors:
                    flash(error, "error")
                cleanup_file(app.config["UPLOAD_IMAGE_FOLDER"], poster_filename)
                cleanup_file(app.config["UPLOAD_VIDEO_FOLDER"], video_filename)
                return render_template("upload.html", movie=movie_data)

            movie = Movie(**movie_data, poster=poster_filename, video=video_filename)
            db.session.add(movie)
            db.session.commit()
            flash("Movie uploaded successfully.", "success")
            return redirect(url_for("watch", movie_id=movie.id))

        return render_template("upload.html", movie={})

    @app.route("/edit/<int:movie_id>", methods=["GET", "POST"])
    @admin_required
    def edit(movie_id):
        movie = Movie.query.get_or_404(movie_id)

        if request.method == "POST":
            verify_csrf()
            movie_data, errors = read_movie_form()
            poster_file = request.files.get("poster")
            video_file = request.files.get("video")
            old_poster = movie.poster
            old_video = movie.video
            new_poster = None
            new_video = None

            if poster_file and poster_file.filename:
                new_poster, poster_error = save_upload(
                    poster_file,
                    app.config["UPLOAD_IMAGE_FOLDER"],
                    app.config["ALLOWED_IMAGE_EXTENSIONS"],
                )
                if poster_error:
                    errors.append(poster_error)

            if video_file and video_file.filename:
                new_video, video_error = save_upload(
                    video_file,
                    app.config["UPLOAD_VIDEO_FOLDER"],
                    app.config["ALLOWED_VIDEO_EXTENSIONS"],
                )
                if video_error:
                    errors.append(video_error)

            if errors:
                for error in errors:
                    flash(error, "error")
                cleanup_file(app.config["UPLOAD_IMAGE_FOLDER"], new_poster)
                cleanup_file(app.config["UPLOAD_VIDEO_FOLDER"], new_video)
                for key, value in movie_data.items():
                    setattr(movie, key, value)
                return render_template("edit.html", movie=movie)

            for key, value in movie_data.items():
                setattr(movie, key, value)
            if new_poster:
                movie.poster = new_poster
                cleanup_file(app.config["UPLOAD_IMAGE_FOLDER"], old_poster)
            if new_video:
                movie.video = new_video
                cleanup_file(app.config["UPLOAD_VIDEO_FOLDER"], old_video)

            db.session.commit()
            flash("Movie updated successfully.", "success")
            return redirect(url_for("watch", movie_id=movie.id))

        return render_template("edit.html", movie=movie)

    @app.route("/delete/<int:movie_id>", methods=["POST"])
    @admin_required
    def delete(movie_id):
        verify_csrf()
        movie = Movie.query.get_or_404(movie_id)
        cleanup_file(app.config["UPLOAD_IMAGE_FOLDER"], movie.poster)
        cleanup_file(app.config["UPLOAD_VIDEO_FOLDER"], movie.video)
        db.session.delete(movie)
        db.session.commit()
        flash("Movie deleted successfully.", "success")
        return redirect(url_for("index"))

    @app.route("/watch/<int:movie_id>")
    @login_required
    def watch(movie_id):
        movie = Movie.query.get_or_404(movie_id)
        related_movies = (
            Movie.query.filter(Movie.id != movie.id, Movie.genre.ilike(f"%{movie.genre}%"))
            .order_by(Movie.rating.desc(), Movie.created_at.desc())
            .limit(10)
            .all()
        )
        if not related_movies:
            related_movies = (
                Movie.query.filter(Movie.id != movie.id)
                .order_by(Movie.rating.desc(), Movie.created_at.desc())
                .limit(10)
                .all()
            )
        return render_template("watch.html", movie=movie, related_movies=related_movies)


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)


def get_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def verify_csrf():
    form_token = request.form.get("csrf_token", "")
    session_token = session.get("csrf_token", "")
    if not form_token or not session_token or not secrets.compare_digest(form_token, session_token):
        abort(400, description="Invalid security token.")


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if not get_current_user():
            flash("Please log in to continue.", "error")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        user = get_current_user()
        if not user:
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("login", next=request.path))
        if not user.is_admin:
            flash("Admin access required.", "error")
            return redirect(url_for("index"))
        return view(*args, **kwargs)

    return wrapped_view


def validate_registration(username, email, password, confirm_password):
    errors = []
    if len(username) < 3:
        errors.append("Username must be at least 3 characters.")
    if "@" not in email or "." not in email:
        errors.append("Enter a valid email address.")
    if len(password) < 8:
        errors.append("Password must be at least 8 characters.")
    if password != confirm_password:
        errors.append("Passwords do not match.")
    if User.query.filter_by(username=username).first():
        errors.append("Username is already taken.")
    if User.query.filter_by(email=email).first():
        errors.append("Email is already registered.")
    return errors


def read_movie_form():
    title = sanitize_text(request.form.get("title", ""), 160)
    description = sanitize_textarea(request.form.get("description", ""), 3000)
    genre = sanitize_text(request.form.get("genre", ""), 80)
    director = sanitize_text(request.form.get("director", ""), 120)
    cast = sanitize_textarea(request.form.get("cast", ""), 1000)
    duration = sanitize_text(request.form.get("duration", ""), 40)
    year_raw = sanitize_text(request.form.get("year", ""), 4)
    rating_raw = sanitize_text(request.form.get("rating", ""), 4)

    movie_data = {
        "title": title,
        "description": description,
        "genre": genre,
        "year": None,
        "duration": duration,
        "director": director,
        "cast": cast,
        "rating": None,
    }
    errors = []

    required_fields = {
        "Title": title,
        "Description": description,
        "Genre": genre,
        "Duration": duration,
        "Director": director,
        "Cast": cast,
    }
    for label, value in required_fields.items():
        if not value:
            errors.append(f"{label} is required.")

    try:
        year = int(year_raw)
        if year < 1888 or year > 2100:
            raise ValueError
        movie_data["year"] = year
    except ValueError:
        errors.append("Year must be a valid movie year.")

    try:
        rating = round(float(rating_raw), 1)
        if rating < 0 or rating > 10:
            raise ValueError
        movie_data["rating"] = rating
    except ValueError:
        errors.append("Rating must be a number between 0 and 10.")

    return movie_data, errors


def sanitize_text(value, max_length):
    return " ".join((value or "").strip().split())[:max_length]


def sanitize_textarea(value, max_length):
    return (value or "").strip()[:max_length]


def allowed_file(filename, allowed_extensions):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_extensions


def save_upload(file_storage, upload_folder, allowed_extensions):
    original_name = secure_filename(file_storage.filename or "")
    if not original_name:
        return None, "Invalid file name."
    if not allowed_file(original_name, allowed_extensions):
        extensions = ", ".join(sorted(allowed_extensions))
        return None, f"Unsupported file type. Allowed: {extensions}."

    extension = original_name.rsplit(".", 1)[1].lower()
    filename = f"{uuid4().hex}.{extension}"
    file_storage.save(Path(upload_folder) / filename)
    return filename, None


def cleanup_file(upload_folder, filename):
    if not filename:
        return
    path = Path(upload_folder) / filename
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        pass


def movies_by_genre(genre):
    return (
        Movie.query.filter(Movie.genre.ilike(f"%{genre}%"))
        .order_by(Movie.created_at.desc())
        .limit(12)
        .all()
    )


app = create_app()
application = app


if __name__ == "__main__":
    app.run(debug=True)
