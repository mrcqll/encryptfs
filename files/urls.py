from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("register/", views.register, name="register"),
    path("login/", views.sign_in, name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("upload/", views.upload_file, name="upload"),
    path("download/<int:file_id>/", views.download_file, name="download"),
    path("files/<int:file_id>/delete/confirm/", views.delete_confirm, name="delete_confirm"),
    path("files/<int:file_id>/delete/", views.delete_file, name="delete"),
    path("files/<int:file_id>/shares/", views.manage_shares, name="shares"),
    path("files/<int:file_id>/shares/<int:share_id>/revoke/", views.revoke_share, name="revoke"),
    path("shared/", views.shared_download, name="shared"),
    path("shares/", views.share_links, name="share_links"),
    path("activity/", views.activity, name="activity"),
    path("activity/clear/", views.clear_activity, name="clear_activity"),
    path("account/", views.account, name="account"),
    path("account/delete/", views.delete_account, name="delete_account"),
    path("account/photo/", views.profile_picture, name="profile_picture"),
    path("account/photo/source/", views.profile_picture, {"source": True}, name="profile_picture_source"),
    path("account/photo/remove/", views.remove_profile_picture, name="remove_profile_picture"),
]
