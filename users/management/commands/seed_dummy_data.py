import random
from datetime import date, time, timedelta
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from django.core.files.base import ContentFile

from users.models import User, OTP, Friendlist, FriendRequest, BlockedUser
from memory.models import Person, FamilyTree, Memory, MemoryImage
from condolence.models import Condolence
from event.models import Event, EventImage
from chat.models import ChatRoom, Message
from post.models import Post, PostMedia, Comment, Report, PostReaction, CommentReaction
from subscriptions.models import Plan, Subscription, WebhookEvent
from notifications.models import Notification, FCMDevice

DUMMY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
    b"\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


class Command(BaseCommand):
    help = "Seed database with rich, realistic dummy data for all models"

    @transaction.atomic
    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE("Seeding dummy data across all apps..."))

        # ----------------------------------------------------
        # 1. Users
        # ----------------------------------------------------
        self.stdout.write("Creating Users...")
        admin_user, _ = User.objects.get_or_create(
            email="admin@gmail.com",
            defaults={
                "username": "admin",
                "name": "System Administrator",
                "is_staff": True,
                "is_superuser": True,
                "is_active": True,
                "is_verified": True,
                "about": "Main administrator for Inspirit platform.",
            },
        )
        admin_user.set_password("admin")
        admin_user.is_staff = True
        admin_user.is_superuser = True
        admin_user.is_active = True
        admin_user.is_verified = True
        admin_user.save()

        user_data = [
            {
                "email": "sarah.jenkins@example.com",
                "username": "sarah_j",
                "name": "Sarah Jenkins",
                "about": "Storyteller, family archivist, and lover of ancestry.",
                "subscription_status": "gold",
            },
            {
                "email": "michael.chang@example.com",
                "username": "mchang",
                "name": "Michael Chang",
                "about": "Musician, tech enthusiast, cherishing family traditions.",
                "subscription_status": "premium",
            },
            {
                "email": "emily.watson@example.com",
                "username": "emily_w",
                "name": "Emily Watson",
                "about": "Teacher, painter, keeping memories alive through art.",
                "subscription_status": "basic",
            },
            {
                "email": "david.miller@example.com",
                "username": "dmiller",
                "name": "David Miller",
                "about": "History buff and outdoor explorer.",
                "subscription_status": None,
            },
            {
                "email": "lisa.anderson@example.com",
                "username": "lisa_a",
                "name": "Lisa Anderson",
                "about": "Community coordinator and compassionate listener.",
                "subscription_status": None,
            },
            {
                "email": "james.wilson@example.com",
                "username": "jwilson",
                "name": "James Wilson",
                "about": "Writer, researcher, and avid genealogist.",
                "subscription_status": None,
            },
        ]

        users = {}
        for u in user_data:
            user_obj, created = User.objects.get_or_create(
                email=u["email"],
                defaults={
                    "username": u["username"],
                    "name": u["name"],
                    "about": u["about"],
                    "subscription_status": u["subscription_status"],
                    "is_active": True,
                    "is_verified": True,
                    "stripe_customer_id": f"cus_test_{u['username']}",
                },
            )
            user_obj.set_password("password123")
            user_obj.is_active = True
            user_obj.is_verified = True
            user_obj.save()
            users[u["username"]] = user_obj

        sarah = users["sarah_j"]
        michael = users["mchang"]
        emily = users["emily_w"]
        david = users["dmiller"]
        lisa = users["lisa_a"]
        james = users["jwilson"]

        # ----------------------------------------------------
        # 2. OTPs
        # ----------------------------------------------------
        self.stdout.write("Creating OTP entries...")
        now = timezone.now()
        OTP.objects.update_or_create(
            email="test_verify@example.com",
            defaults={
                "password": "hashed_secret_password_sample",
                "otp_code": "123456",
                "created_at": now,
                "expires_at": now + timedelta(minutes=10),
            },
        )

        # ----------------------------------------------------
        # 3. Friendships, FriendRequests & Blocked Users
        # ----------------------------------------------------
        self.stdout.write("Creating Friendships & Requests...")
        friend_pairs = [
            (sarah, michael),
            (michael, sarah),
            (sarah, emily),
            (emily, sarah),
            (michael, david),
            (david, michael),
            (emily, lisa),
            (lisa, emily),
        ]
        for u1, u2 in friend_pairs:
            Friendlist.objects.get_or_create(
                user=u1,
                friends=u2,
                defaults={"is_following": True},
            )

        FriendRequest.objects.get_or_create(
            sender=david,
            receiver=sarah,
            defaults={"status": "accepted"},
        )
        FriendRequest.objects.get_or_create(
            sender=lisa,
            receiver=sarah,
            defaults={"status": "pending"},
        )
        FriendRequest.objects.get_or_create(
            sender=james,
            receiver=michael,
            defaults={"status": "pending"},
        )
        FriendRequest.objects.get_or_create(
            sender=emily,
            receiver=james,
            defaults={"status": "rejected"},
        )

        BlockedUser.objects.get_or_create(
            user=david,
            blocked_user=james,
        )

        # ----------------------------------------------------
        # 4. Plans, Subscriptions & Webhook Events
        # ----------------------------------------------------
        self.stdout.write("Creating Plans and Subscriptions...")
        plan_basic, _ = Plan.objects.get_or_create(
            stripe_price_id="price_inspirit_basic_monthly",
            defaults={
                "name": "Basic Monthly",
                "description": "Unlimited memory uploads and community access.",
                "price": 4.99,
                "interval": "month",
                "interval_count": 1,
                "trial_period_days": 14,
                "is_active": True,
            },
        )
        plan_premium, _ = Plan.objects.get_or_create(
            stripe_price_id="price_inspirit_premium_monthly",
            defaults={
                "name": "Premium Monthly",
                "description": "Family tree collaboration, priority support, and HD media.",
                "price": 9.99,
                "interval": "month",
                "interval_count": 1,
                "trial_period_days": 7,
                "is_active": True,
            },
        )
        plan_gold, _ = Plan.objects.get_or_create(
            stripe_price_id="price_inspirit_gold_yearly",
            defaults={
                "name": "Gold Annual",
                "description": "All Premium features with unlimited storage and archival export.",
                "price": 89.99,
                "interval": "year",
                "interval_count": 1,
                "is_active": True,
            },
        )

        Subscription.objects.get_or_create(
            stripe_subscription_id="sub_test_sarah_gold",
            defaults={
                "user": sarah,
                "plan": plan_gold,
                "stripe_customer_id": sarah.stripe_customer_id,
                "status": "active",
                "current_period_start": now - timedelta(days=30),
                "current_period_end": now + timedelta(days=335),
            },
        )
        Subscription.objects.get_or_create(
            stripe_subscription_id="sub_test_michael_premium",
            defaults={
                "user": michael,
                "plan": plan_premium,
                "stripe_customer_id": michael.stripe_customer_id,
                "status": "active",
                "current_period_start": now - timedelta(days=5),
                "current_period_end": now + timedelta(days=25),
            },
        )
        Subscription.objects.get_or_create(
            stripe_subscription_id="sub_test_emily_basic",
            defaults={
                "user": emily,
                "plan": plan_basic,
                "stripe_customer_id": emily.stripe_customer_id,
                "status": "trialing",
                "trial_start": now - timedelta(days=2),
                "trial_end": now + timedelta(days=12),
                "current_period_start": now - timedelta(days=2),
                "current_period_end": now + timedelta(days=28),
            },
        )

        WebhookEvent.objects.get_or_create(
            stripe_event_id="evt_test_invoice_payment_succeeded_001",
            defaults={
                "event_type": "invoice.payment_succeeded",
                "processed": True,
            },
        )
        WebhookEvent.objects.get_or_create(
            stripe_event_id="evt_test_subscription_created_002",
            defaults={
                "event_type": "customer.subscription.created",
                "processed": True,
            },
        )

        # ----------------------------------------------------
        # 5. Persons, Memories, Family Trees
        # ----------------------------------------------------
        self.stdout.write("Creating Persons, Memories & Family Trees...")
        person_eleanor, _ = Person.objects.get_or_create(
            full_name="Eleanor Vance",
            defaults={
                "date_of_birth": date(1935, 4, 12),
                "date_of_death": date(2018, 11, 20),
                "description": "Loving grandmother, watercolor artist, and avid gardener whose warmth illuminated every room.",
                "privacy": "friends",
            },
        )
        person_arthur, _ = Person.objects.get_or_create(
            full_name="Arthur Jenkins",
            defaults={
                "date_of_birth": date(1930, 1, 15),
                "date_of_death": date(2015, 8, 3),
                "description": "Dedicated history teacher, veteran, and beloved patriarch of the Jenkins family.",
                "privacy": "friends",
            },
        )
        person_clara, _ = Person.objects.get_or_create(
            full_name="Clara Chang",
            defaults={
                "date_of_birth": date(1950, 9, 8),
                "date_of_death": date(2023, 5, 14),
                "description": "Classical pianist, mother of three, and lifelong volunteer at community music schools.",
                "privacy": "friends",
            },
        )
        person_robert, _ = Person.objects.get_or_create(
            full_name="Robert Watson",
            defaults={
                "date_of_birth": date(1942, 7, 22),
                "date_of_death": date(2021, 3, 10),
                "description": "Architect and craftsman who designed sustainable homes and loved mountain hiking.",
                "privacy": "private",
            },
        )

        FamilyTree.objects.get_or_create(user=sarah)
        FamilyTree.objects.get_or_create(user=michael)

        mem_eleanor, _ = Memory.objects.get_or_create(
            title="Summer at Lake Tahoe 1995",
            person=person_eleanor,
            defaults={
                "user": sarah,
                "date_of_memory": date(1995, 7, 18),
                "description": (
                    "We rented a wooden cabin right by the lake. Grandma Eleanor taught all the grandchildren "
                    "how to paint pine trees with watercolors on the deck as the sun set over the Sierra peaks."
                ),
            },
        )
        mem_eleanor_bday, _ = Memory.objects.get_or_create(
            title="Grandma's 80th Birthday Celebration",
            person=person_eleanor,
            defaults={
                "user": sarah,
                "date_of_memory": date(2015, 4, 12),
                "description": (
                    "Four generations gathered in the back garden. She blew out the candles with a smile that "
                    "reminded everyone how deeply loved she was."
                ),
            },
        )
        mem_arthur, _ = Memory.objects.get_or_create(
            title="Columbia River Fishing Expedition",
            person=person_arthur,
            defaults={
                "user": sarah,
                "date_of_memory": date(2002, 6, 14),
                "description": (
                    "Early morning mist over the river. Grandfather Arthur shared stories of resilience and "
                    "perseverance while waiting patiently for the salmon run."
                ),
            },
        )
        mem_clara, _ = Memory.objects.get_or_create(
            title="Chopin Nocturne at the Spring Concert",
            person=person_clara,
            defaults={
                "user": michael,
                "date_of_memory": date(2012, 5, 20),
                "description": (
                    "Mother performed Nocturne in E-flat major. Her graceful touch and dedication inspired my own "
                    "musical journey from that day onward."
                ),
            },
        )
        mem_robert, _ = Memory.objects.get_or_create(
            title="Building the Mountain Cabin Together",
            person=person_robert,
            defaults={
                "user": emily,
                "date_of_memory": date(2008, 9, 10),
                "description": (
                    "Dad showed us how each beam and joint had a purpose. It wasn't just wood and stone, but a sanctuary "
                    "for our family to reconnect."
                ),
            },
        )

        if not mem_eleanor.images.exists():
            MemoryImage.objects.create(
                memory=mem_eleanor,
                image=ContentFile(DUMMY_PNG, name="tahoe_memory.png"),
            )

        # ----------------------------------------------------
        # 6. Condolences
        # ----------------------------------------------------
        self.stdout.write("Creating Condolences...")
        Condolence.objects.get_or_create(
            user=michael,
            person=person_eleanor,
            defaults={
                "condolence_message": (
                    "Eleanor was such a joyful and bright spirit. Her stories, laughter, and kindness will forever "
                    "resonate in all who knew her."
                )
            },
        )
        Condolence.objects.get_or_create(
            user=emily,
            person=person_eleanor,
            defaults={
                "condolence_message": (
                    "Sending our deepest love and comfort. Grandma Eleanor’s artistic spirit lives on through the beauty "
                    "she brought into our world."
                )
            },
        )
        Condolence.objects.get_or_create(
            user=david,
            person=person_arthur,
            defaults={
                "condolence_message": (
                    "Arthur was a true inspiration and hero to our community. Rest in eternal peace."
                )
            },
        )
        Condolence.objects.get_or_create(
            user=sarah,
            person=person_clara,
            defaults={
                "condolence_message": (
                    "Clara's melody touched so many souls. My heart goes out to Michael and the entire Chang family."
                )
            },
        )

        # ----------------------------------------------------
        # 7. Events
        # ----------------------------------------------------
        self.stdout.write("Creating Events...")
        ev1, _ = Event.objects.get_or_create(
            title="Annual Remembrance Walk & Gathering",
            user=sarah,
            defaults={
                "event_type": "Memorial Service",
                "date": date(2026, 10, 15),
                "time": time(10, 0),
                "location": "Greenwood Heritage Park, Pavilion A",
                "details": (
                    "A peaceful morning walk and memory sharing session to honor our ancestors and loved ones. "
                    "Refreshments and storyboards provided."
                ),
            },
        )
        if not ev1.images.exists():
            EventImage.objects.create(
                event=ev1,
                image=ContentFile(DUMMY_PNG, name="remembrance_event.png"),
            )

        Event.objects.get_or_create(
            title="Celebration of Life Memorial Concert",
            user=michael,
            defaults={
                "event_type": "Celebration of Life",
                "date": date(2026, 11, 8),
                "time": time(14, 30),
                "location": "Grace Memorial Chapel & Gardens",
                "details": (
                    "A musical celebration in honor of Clara Chang, featuring classical performances by family and friends."
                ),
            },
        )
        Event.objects.get_or_create(
            title="Genealogy & Heritage Workshop",
            user=emily,
            defaults={
                "event_type": "Funeral",
                "date": date(2026, 10, 28),
                "time": time(18, 0),
                "location": "Online / Virtual Hall",
                "details": (
                    "Learn techniques to scan vintage family photographs, restore heirloom letters, and document ancestral trees."
                ),
            },
        )

        # ----------------------------------------------------
        # 8. Posts, Comments, Reactions & Reports
        # ----------------------------------------------------
        self.stdout.write("Creating Posts, Comments & Reactions...")
        post1, _ = Post.objects.get_or_create(
            user=sarah,
            content=(
                "Remembering our wonderful summer with Grandma Eleanor. Even as years go by, the lessons she taught us "
                "about gentleness and creativity stay vibrant. Here is the Lake Tahoe memory we hold dear."
            ),
            defaults={
                "memory": mem_eleanor,
                "react_count": 4,
            },
        )

        post2, _ = Post.objects.get_or_create(
            user=michael,
            content=(
                "Reflecting on legacy today. In honor of our elders who taught us resilience through music and craft, "
                "we gathered to listen to their favorite compositions together."
            ),
            defaults={
                "react_count": 3,
            },
        )

        if not post2.media.exists():
            PostMedia.objects.create(
                post=post2,
                file=ContentFile(DUMMY_PNG, name="ancestors_gathering.png"),
            )

        post3, _ = Post.objects.get_or_create(
            user=emily,
            content=(
                "Thank you to everyone who joined us for the remembrance ceremony yesterday. Your presence, warm hugs, "
                "and shared anecdotes meant everything to our family."
            ),
            defaults={
                "react_count": 2,
            },
        )

        post4, _ = Post.objects.get_or_create(
            user=david,
            content="Mark your calendars! The upcoming heritage walk is just around the corner. We hope to see everyone there.",
            defaults={
                "scheduled_date": date(2026, 10, 1),
                "scheduled_time": time(9, 0),
                "react_count": 1,
            },
        )

        # Post reactions
        for reacting_user in [michael, emily, david, lisa]:
            PostReaction.objects.get_or_create(user=reacting_user, post=post1)
        for reacting_user in [sarah, emily, lisa]:
            PostReaction.objects.get_or_create(user=reacting_user, post=post2)
        for reacting_user in [sarah, michael]:
            PostReaction.objects.get_or_create(user=reacting_user, post=post3)

        # Comments
        c1, _ = Comment.objects.get_or_create(
            post=post1,
            user=michael,
            defaults={
                "text": "Such a treasured memory! I still remember the painting she gifted us that summer.",
                "react_count": 2,
            },
        )
        c2, _ = Comment.objects.get_or_create(
            post=post1,
            user=emily,
            defaults={
                "text": "A beautiful tribute, Sarah. Love to you and all the Jenkins family.",
                "react_count": 1,
            },
        )
        c3, _ = Comment.objects.get_or_create(
            post=post2,
            user=lisa,
            defaults={
                "text": "Music truly connects the past and the present in ways words cannot express.",
                "react_count": 1,
            },
        )

        # Comment reactions
        CommentReaction.objects.get_or_create(user=sarah, comment=c1)
        CommentReaction.objects.get_or_create(user=emily, comment=c1)
        CommentReaction.objects.get_or_create(user=sarah, comment=c2)
        CommentReaction.objects.get_or_create(user=michael, comment=c3)

        # Report
        Report.objects.get_or_create(
            post=post4,
            user=lisa,
            defaults={
                "complaint_type": Report.ComplaintType.SPAM,
                "status": "pending",
                "details": "Checking if this belongs on the community bulletin board.",
            },
        )

        # ----------------------------------------------------
        # 9. Chat Rooms & Messages
        # ----------------------------------------------------
        self.stdout.write("Creating Chat Rooms and Messages...")
        # Room 1: Sarah & Michael (1-on-1)
        room1 = ChatRoom.objects.filter(participants=sarah).filter(participants=michael).first()
        if not room1:
            room1 = ChatRoom.objects.create()
            room1.participants.add(sarah, michael)

        Message.objects.get_or_create(
            room=room1,
            sender=sarah,
            content="Hi Michael! Are you still planning the musical tribute for next month?",
            defaults={"is_read": True},
        )
        Message.objects.get_or_create(
            room=room1,
            sender=michael,
            content="Yes! We just finalized the setlist with Chopin and Bach pieces. Can't wait to share it.",
            defaults={"is_read": True},
        )

        # Room 2: Group Chat (Sarah, Michael, Emily) - has admin
        room2 = ChatRoom.objects.filter(participants=sarah).filter(participants=michael).filter(participants=emily).first()
        if not room2:
            room2 = ChatRoom.objects.create(admin=sarah)
            room2.participants.add(sarah, michael, emily)

        Message.objects.get_or_create(
            room=room2,
            sender=sarah,
            content="Welcome everyone! Let's coordinate the family archive photos here.",
            defaults={"is_read": True},
        )
        Message.objects.get_or_create(
            room=room2,
            sender=emily,
            content="I found an album with over 40 photos from the 1960s! I'll digitize them this weekend.",
            defaults={"is_read": True},
        )
        Message.objects.get_or_create(
            room=room2,
            sender=michael,
            content="Wonderful! Let me know if you need help scanning them in high resolution.",
            defaults={"is_read": False},
        )

        # ----------------------------------------------------
        # 10. Notifications & FCM Devices
        # ----------------------------------------------------
        self.stdout.write("Creating Notifications and FCM Devices...")
        FCMDevice.objects.get_or_create(
            user=sarah,
            registration_token="fcm_token_sarah_android_sample_12345",
            defaults={
                "device_type": "android",
                "device_name": "Samsung Galaxy S23",
                "is_active": True,
            },
        )
        FCMDevice.objects.get_or_create(
            user=michael,
            registration_token="fcm_token_michael_ios_sample_67890",
            defaults={
                "device_type": "ios",
                "device_name": "iPhone 15 Pro",
                "is_active": True,
            },
        )
        FCMDevice.objects.get_or_create(
            user=emily,
            registration_token="fcm_token_emily_web_sample_11223",
            defaults={
                "device_type": "web",
                "device_name": "Chrome on MacOS",
                "is_active": True,
            },
        )

        if not Notification.objects.filter(recipient=sarah, notification_type="system").exists():
            Notification.objects.create(
                recipient=sarah,
                actor=admin_user,
                notification_type="system",
                title="Welcome to Inspirit!",
                message="Welcome to Inspirit! Preserve memories, honor loved ones, and connect with your family.",
                is_read=True,
                is_sent=True,
                sent_at=now - timedelta(days=5),
            )

        if not Notification.objects.filter(recipient=sarah, notification_type="subscription_update").exists():
            Notification.objects.create(
                recipient=sarah,
                actor=None,
                notification_type="subscription_update",
                title="Gold Membership Active",
                message="Your Inspirit Gold subscription is active until next year. Thank you for your support!",
                is_read=True,
                is_sent=True,
                sent_at=now - timedelta(days=1),
                extra_data={"plan": "gold"},
            )

        if not Notification.objects.filter(recipient=sarah, actor=lisa, notification_type="friend_request").exists():
            Notification.objects.create(
                recipient=sarah,
                actor=lisa,
                notification_type="friend_request",
                title="New Friend Request",
                message="Lisa Anderson sent you a friend request.",
                is_read=False,
                is_sent=True,
                sent_at=now - timedelta(hours=2),
                extra_data={"sender_id": lisa.id},
            )

        self.stdout.write(self.style.SUCCESS("Successfully seeded dummy data for all models across the project!"))
