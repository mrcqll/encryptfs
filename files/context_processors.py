from .models import ProfilePicture


def account_picture(request):
    return {
        "has_profile_picture": request.user.is_authenticated
        and ProfilePicture.objects.filter(user=request.user).exists(),
    }
