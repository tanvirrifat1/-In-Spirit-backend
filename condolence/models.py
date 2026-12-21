from django.db import models

# Create your models here.
class Condolence(models.Model):
    user= models.ForeignKey('users.User', on_delete=models.CASCADE)
    person= models.ForeignKey('memory.Person', related_name='condolences_received', on_delete=models.CASCADE)
    condolence_message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.condolence_message