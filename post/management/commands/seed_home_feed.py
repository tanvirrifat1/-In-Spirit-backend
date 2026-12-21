"""Seed demo data so a user's Home and Explore pages have something to show.

Creates a few demo friends of the target user (default: the superuser from
DJANGO_SUPERUSER_EMAIL), memorials with memories, events, posts with
generated photos, likes, comments and the notifications those trigger, plus
condolences, candles, flowers and donations on the memorials (flowers and
donations use payment_status 'demo': no Stripe payment), and chats: three
one-to-one rooms and a group with the target user. Chat messages are
bulk-created, so they send no push notifications. The target user's profile
gets a photo and an about text (only when empty), a family tree (only when it
has just the user), pending friend requests (with the notification the app
sends for one) and a welcome notification. Safe to run more than once:
existing demo rows are reused, not duplicated.

    python manage.py seed_home_feed
    python manage.py seed_home_feed --email someone@example.com
"""
import io
import os
import random
from datetime import date, time, timedelta

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFilter

from chat.models import ChatRoom, Message, RoomReadState
from condolence.models import Condolence
from event.models import Event, EventImage
from notifications.models import Notification
from memory.models import FamilyMember, FamilyRelation, Memory, MemoryImage, Person
from post.models import Comment, CommentReaction, Post, PostMedia, PostReaction
from tribute.models import Candle, Donation, FlowerItem, FlowerOrder
from users.models import BlockedUser, FriendRequest, Friendlist, User

DEMO_PASSWORD = 'password123'

FRIENDS = [
    ('sarah.jenkins@inspirit.demo', 'sarah_j', 'Sarah Jenkins', 'Storyteller and family archivist.', ((196, 160, 120), (120, 90, 70))),
    ('michael.chang@inspirit.demo', 'mchang', 'Michael Chang', 'Musician cherishing family traditions.', ((120, 150, 110), (60, 90, 70))),
    ('emily.watson@inspirit.demo', 'emily_w', 'Emily Watson', 'Teacher and painter.', ((170, 140, 180), (100, 80, 120))),
    ('david.miller@inspirit.demo', 'dmiller', 'David Miller', 'History buff and outdoor explorer.', ((110, 140, 170), (60, 80, 110))),
]

# (palette top, palette bottom, sun colour) for the generated landscape photos
SCENES = {
    'lake': ((250, 196, 140), (110, 130, 170), (255, 236, 200)),
    'garden': ((214, 230, 190), (120, 160, 100), (255, 250, 220)),
    'mountain': ((180, 205, 230), (90, 110, 140), (255, 255, 240)),
    'eleanor': ((235, 215, 190), (170, 140, 110), (255, 245, 225)),
    'clara': ((200, 210, 225), (120, 130, 160), (255, 250, 240)),
    'harold': ((225, 215, 200), (140, 125, 105), (255, 248, 230)),
    'chapel': ((230, 220, 235), (140, 120, 150), (255, 250, 245)),
    'park': ((205, 228, 200), (95, 135, 95), (255, 252, 225)),
    'family': ((240, 215, 190), (150, 110, 90), (255, 240, 215)),
}


def _jpg(img):
    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=85)
    return buf.getvalue()


def _gradient(size, top, bottom):
    w, h = size
    img = Image.new('RGB', size, top)
    draw = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(h - 1, 1)
        draw.line([(0, y), (w, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return img


def landscape(kind, size=(1200, 900), seed=0):
    """A soft painted-looking landscape so posts have a real photo to show."""
    top, bottom, sun = SCENES[kind]
    rnd = random.Random(seed)
    w, h = size
    img = _gradient(size, top, bottom)
    draw = ImageDraw.Draw(img)
    r = int(h * 0.12)
    cx, cy = int(w * rnd.uniform(0.3, 0.7)), int(h * 0.38)
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=sun)
    for layer in range(3):
        base = int(h * (0.55 + layer * 0.12))
        shade = tuple(max(0, int(c * (0.75 - layer * 0.15))) for c in bottom)
        pts = [(0, h)]
        for x in range(0, w + 80, 80):
            pts.append((x, base - rnd.randint(0, int(h * 0.12))))
        pts.append((w, h))
        draw.polygon(pts, fill=shade)
    return _jpg(img.filter(ImageFilter.GaussianBlur(2)))


def avatar(colors, size=400):
    """Round-looking gradient avatar with a simple head-and-shoulders shape."""
    img = _gradient((size, size), colors[0], colors[1])
    draw = ImageDraw.Draw(img)
    light = tuple(min(255, c + 70) for c in colors[0])
    draw.ellipse([size * 0.32, size * 0.18, size * 0.68, size * 0.54], fill=light)
    draw.ellipse([size * 0.15, size * 0.58, size * 0.85, size * 1.2], fill=light)
    return _jpg(img)


class Command(BaseCommand):
    help = "Seed demo friends, memorials, posts, likes and comments for a user's home feed"

    def add_arguments(self, parser):
        parser.add_argument(
            '--email',
            default=os.getenv('DJANGO_SUPERUSER_EMAIL', 'admin@gmail.com'),
            help='The user whose home feed gets the data (default: DJANGO_SUPERUSER_EMAIL)',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        me = User.objects.filter(email=options['email']).first()
        if me is None:
            raise CommandError(f"No user with email {options['email']}")

        # Friends (both directions, as the app's accept flow creates them)
        friends = []
        for email, username, name, about, colors in FRIENDS:
            u, created = User.objects.get_or_create(
                email=email,
                defaults={'username': username, 'name': name, 'about': about,
                          'is_active': True, 'is_verified': True},
            )
            if created:
                u.set_password(DEMO_PASSWORD)
                u.save()
            if not u.profile_photo:
                u.profile_photo.save(f'{username}.jpg', ContentFile(avatar(colors)), save=True)
            Friendlist.objects.get_or_create(user=me, friends=u, defaults={'is_following': True})
            Friendlist.objects.get_or_create(user=u, friends=me, defaults={'is_following': True})
            friends.append(u)
        sarah, michael, emily, david = friends

        # The target user's own profile: fill only what is empty.
        if not me.profile_photo:
            me.profile_photo.save('me.jpg', ContentFile(avatar(((150, 170, 140), (80, 100, 80)))), save=False)
        if not me.about:
            me.about = 'Keeping our family stories alive, one memory at a time.'
        me.save()

        # A pending friend request (Profile > Friends shows Accept / Reject).
        lisa, created = User.objects.get_or_create(
            email='lisa.anderson@inspirit.demo',
            defaults={'username': 'lisa_a', 'name': 'Lisa Anderson', 'about': 'Community coordinator.',
                      'is_active': True, 'is_verified': True},
        )
        if created:
            lisa.set_password(DEMO_PASSWORD)
            lisa.save()
        if not lisa.profile_photo:
            lisa.profile_photo.save('lisa_a.jpg', ContentFile(avatar(((220, 170, 150), (150, 100, 90)))), save=True)
        if not Friendlist.objects.filter(user=me, friends=lisa).exists():
            FriendRequest.objects.get_or_create(sender=lisa, receiver=me, defaults={'status': 'pending'})

        # A second request, sent the way the app sends one (with its notification),
        # so Notifications > Requests has something even after Lisa's is answered.
        james, created = User.objects.get_or_create(
            email='james.wilson@inspirit.demo',
            defaults={'username': 'jwilson', 'name': 'James Wilson', 'about': 'Writer and genealogist.',
                      'is_active': True, 'is_verified': True},
        )
        if created:
            james.set_password(DEMO_PASSWORD)
            james.save()
        if not james.profile_photo:
            james.profile_photo.save('jwilson.jpg', ContentFile(avatar(((160, 150, 120), (100, 90, 70)))), save=True)
        if not Friendlist.objects.filter(user=me, friends=james).exists():
            fr, created = FriendRequest.objects.get_or_create(sender=james, receiver=me, defaults={'status': 'pending'})
            if created:
                from notifications.notification_utils import notify_friend_request_received
                notify_friend_request_received(fr)

        # Someone the user has blocked, for Settings > Block List.
        kevin, created = User.objects.get_or_create(
            email='kevin.ross@inspirit.demo',
            defaults={'username': 'kross', 'name': 'Kevin Ross', 'is_active': True, 'is_verified': True},
        )
        if created:
            kevin.set_password(DEMO_PASSWORD)
            kevin.save()
        if not kevin.profile_photo:
            kevin.profile_photo.save('kross.jpg', ContentFile(avatar(((120, 130, 150), (70, 80, 100)))), save=True)
        BlockedUser.objects.get_or_create(user=me, blocked_user=kevin)

        if not Notification.objects.filter(recipient=me, notification_type='system').exists():
            Notification.objects.create(
                recipient=me, notification_type='system', title='Welcome to Inspirit',
                message='Create memorials, share memories and stay close to the people who matter.',
            )

        # Memorials shown on memorial posts
        def memorial(owner, name, born, died, text, scene):
            p, _ = Person.objects.get_or_create(
                user=owner, full_name=name,
                defaults={'date_of_birth': born, 'date_of_death': died,
                          'description': text, 'privacy': 'friends'},
            )
            if not p.display_picture:
                p.display_picture.save(f'{scene}.jpg', ContentFile(landscape(scene, (800, 800), seed=len(name))), save=True)
            return p

        eleanor = memorial(sarah, 'Eleanor Vance', date(1935, 4, 12), date(2018, 11, 20),
                           'Loving grandmother, watercolor artist and gardener.', 'eleanor')
        clara = memorial(michael, 'Clara Chang', date(1950, 9, 8), date(2023, 5, 14),
                         'Classical pianist, mother of three, lifelong music volunteer.', 'clara')
        harold = memorial(me, 'Harold Bennett', date(1940, 2, 3), date(2020, 12, 1),
                          'Carpenter, storyteller and the best grandfather anyone could ask for.', 'harold')

        # Memories inside the memorials (memorial detail screen)
        memory_specs = [
            (sarah, eleanor, 'Summer at Lake Tahoe', date(1995, 7, 18),
             'Grandma taught all of us to paint pine trees on the cabin deck as the sun set.', 'lake'),
            (sarah, eleanor, "Grandma's 80th Birthday", date(2015, 4, 12),
             'Four generations in the back garden, and her laugh louder than all of us.', 'garden'),
            (michael, clara, 'The Spring Concert', date(2012, 5, 20),
             'She played the E-flat nocturne and the whole hall held its breath.', 'clara'),
            (me, harold, 'Building the Treehouse', date(1998, 6, 14),
             'Every board measured twice. He let me hammer the last nail.', 'park'),
            (me, harold, 'Sunday Fishing Trips', date(2004, 8, 22),
             'We never caught much, but he always had a story ready for the drive home.', 'lake'),
            # The memories list shows the viewer's own memories, so the target
            # user also gets some on their friends' memorials.
            (me, eleanor, 'Her Watercolour Lessons', date(2010, 3, 5),
             'She gave me my first brush and told me mistakes are just happy accidents.', 'eleanor'),
            (me, clara, 'Piano at Christmas', date(2016, 12, 24),
             'Clara played carols for everyone and pretended not to notice us singing off key.', 'clara'),
        ]
        for i, (owner, person, title, when, text, scene) in enumerate(memory_specs):
            m, _ = Memory.objects.get_or_create(
                person=person, title=title,
                defaults={'user': owner, 'date_of_memory': when, 'description': text},
            )
            if not m.images.exists():
                MemoryImage.objects.create(memory=m, image=ContentFile(landscape(scene, seed=100 + i), name=f'memory_{scene}_{i}.jpg'))

        # Condolences, candles, flowers and donations (memorial detail screen)
        condolences = [
            (sarah, harold, 'Harold was a gentle soul. Thinking of you and your family.'),
            (michael, harold, 'He built things that will last, just like the love he left behind.'),
            (emily, harold, 'Sending you strength and warm memories.'),
            (me, eleanor, 'Eleanor made everyone feel at home. She is deeply missed.'),
            (emily, eleanor, 'Her art lives on in all of us she taught.'),
            (me, clara, 'Her music still plays in our hearts.'),
            (david, clara, 'With deepest sympathy to the Chang family.'),
        ]
        for u, person, text in condolences:
            Condolence.objects.get_or_create(user=u, person=person, condolence_message=text)

        lit = {harold: [sarah, michael, emily, david], eleanor: [me, michael, emily], clara: [me, sarah, david]}
        for person, users in lit.items():
            for u in users:
                Candle.objects.get_or_create(person=person, user=u)

        catalog = list(FlowerItem.objects.filter(is_active=True).order_by('sort_order', 'id'))
        flowers = [(sarah, harold, 0, 3), (emily, harold, 1, 1), (me, eleanor, 2, 2), (michael, eleanor, 0, 5), (me, clara, 1, 2)]
        for u, person, item, qty in flowers if catalog else []:
            f = catalog[item % len(catalog)]
            FlowerOrder.objects.get_or_create(
                person=person, user=u, flower_name=f.name,
                defaults={'flower': f, 'unit_price': f.price, 'quantity': qty,
                          'total': f.price * qty, 'payment_status': 'demo'},
            )
        donations = [(michael, harold, 25, 'For the family, with love.'), (david, harold, 50, 'In memory of a kind man.'),
                     (me, eleanor, 20, 'For her favourite garden charity.'), (sarah, clara, 30, 'For the music school.')]
        for u, person, amount, msg in donations:
            Donation.objects.get_or_create(
                person=person, user=u, message=msg,
                defaults={'amount': amount, 'payment_status': 'demo'},
            )

        # Events (Explore > Event shows the user's and friends'; profiles show each person's)
        today = timezone.localdate()

        # Scheduled posts (Home > calendar icon); they publish themselves when due.
        # Stored in UTC like the app sends them (13:00 / 03:00 UTC = 7 pm / 9 am at UTC+6).
        for content, days, at, memorial_for in [
            ("Five years today since we lost Grandpa Harold. Light a candle with us tonight.",
             17, time(13, 0), harold),
            ("Happy birthday in heaven, Grandpa. The treehouse is still standing.", 46, time(3, 0), None),
        ]:
            Post.objects.update_or_create(
                user=me, content=content,
                defaults={'memorial': memorial_for, 'scheduled_date': today + timedelta(days=days),
                          'scheduled_time': at},
            )
        event_specs = [
            (me, 'Memorial Service', "Harold's Remembrance Gathering", 12, time(11, 0),
             'St. Mary Chapel, 21 Oak Street', 40.7411, -73.9897,
             'Join us to share stories and remember Harold. Tea and cake afterwards.', 'chapel'),
            (me, 'Celebration of Life', 'Treehouse Picnic for Grandpa', 30, time(13, 30),
             'Riverside Park, North Lawn', 40.8007, -73.9719,
             'A family picnic at his favourite park. Bring a photo or a story to share.', 'park'),
            (sarah, 'Memorial Service', 'Annual Remembrance Walk', 20, time(10, 0),
             'Greenwood Heritage Park, Pavilion A', 40.6584, -73.9944,
             'A quiet morning walk and memory sharing to honour our loved ones.', 'garden'),
            (michael, 'Celebration of Life', "Clara's Memorial Concert", 45, time(18, 0),
             'Grace Memorial Hall', 40.7644, -73.9832,
             'An evening of the music Clara loved, played by family and friends.', 'clara'),
        ]
        for i, (owner, kind, title, days, at, place, lat, lng, text, scene) in enumerate(event_specs):
            ev, _ = Event.objects.get_or_create(
                user=owner, title=title,
                defaults={'event_type': kind, 'date': today + timedelta(days=days), 'time': at,
                          'location': place, 'latitude': lat, 'longitude': lng, 'details': text},
            )
            if not ev.images.exists():
                EventImage.objects.create(event=ev, image=ContentFile(landscape(scene, seed=200 + i), name=f'event_{scene}_{i}.jpg'))

        now = timezone.now()
        # (author, text, photo scene or None, memorial or None, age)
        specs = [
            (sarah, 'Watched the sun go down over the lake where Grandma Eleanor taught us to paint. '
                    'Some places hold people inside them forever.', 'lake', None, timedelta(hours=2)),
            (michael, 'Mom would have turned 76 today. We played her favourite Chopin nocturne after dinner '
                      'and nobody said a word until it ended.', None, clara, timedelta(hours=5)),
            (emily, 'Planted Dad\'s roses in the new garden this weekend. They bloomed early, '
                    'like he was saying hello.', 'garden', None, timedelta(days=1)),
            (me, 'Thank you all for the kind words this week. Reading your memories has been a real comfort.',
             None, None, timedelta(days=1, hours=6)),
            (me, 'Found this old view from the hill behind Grandpa Harold\'s workshop. '
                 'He used to say the best ideas arrive at sunset.', 'mountain', None, timedelta(days=4)),
            (david, 'Hiked the trail Grandpa Arthur loved. Left a small stone at the top for him.',
             'mountain', None, timedelta(days=2)),
            (sarah, 'Lighting a candle for Eleanor tonight. Seven years, and I still reach for the phone to call her.',
             None, eleanor, timedelta(days=3)),
        ]
        posts = []
        for i, (author, text, scene, person, age) in enumerate(specs):
            post, created = Post.objects.get_or_create(
                user=author, content=text, defaults={'memorial': person if not scene else None},
            )
            if created:
                # A post may carry a memorial or media, not both.
                if scene and not post.media.exists():
                    PostMedia.objects.create(post=post, file=ContentFile(landscape(scene, seed=i), name=f'{scene}_{i}.jpg'))
                Post.objects.filter(pk=post.pk).update(created_at=now - age)
            posts.append(post)

        # Likes (signals keep react_count in step and notify the post owner)
        likes = {0: [me, michael, emily], 1: [me, sarah, david], 2: [sarah, michael],
                 3: [sarah, michael, emily, david], 4: [sarah, emily], 5: [me, emily], 6: [michael, emily, david]}
        for idx, users in likes.items():
            for u in users:
                if u != posts[idx].user:
                    PostReaction.objects.get_or_create(user=u, post=posts[idx])

        comments = {
            0: [(emily, 'This is beautiful, Sarah. I can almost smell the pine trees.')],
            1: [(sarah, 'Sending you so much love today, Michael.'), (me, 'What a lovely way to remember her.')],
            2: [(michael, 'Those colours are incredible!')],
            3: [(sarah, 'We are always here for you.'), (david, 'Thinking of you, friend.')],
            4: [(emily, 'What a view. He was right about sunsets.')],
            6: [(emily, 'She was one of a kind. Lighting one here too.')],
        }
        for idx, items in comments.items():
            for u, text in items:
                c, created = Comment.objects.get_or_create(post=posts[idx], user=u, text=text)
                if u != me:
                    CommentReaction.objects.get_or_create(user=me, comment=c)

        # Family tree (only when the user has not built one yet)
        me_member = FamilyMember.objects.filter(owner=me, is_me=True).first()
        if me_member is None:
            me_member = FamilyMember.objects.create(owner=me, is_me=True, name=me.name or me.username)
        if FamilyMember.objects.filter(owner=me).count() == 1:
            def member(name, gender, born=None, died=None, **kw):
                return FamilyMember.objects.create(owner=me, name=name, gender=gender,
                                                   birth_date=born, death_date=died, **kw)
            grandpa = member('Harold Bennett', 'male', date(1940, 2, 3), date(2020, 12, 1), memorial=harold)
            if harold.display_picture:
                grandpa.photo.save('harold_tree.jpg', ContentFile(harold.display_picture.read()), save=True)
            grandma = member('Margaret Bennett', 'female', date(1943, 7, 19))
            father = member('Robert Bennett', 'male', date(1966, 3, 11))
            mother = member('Anne Bennett', 'female', date(1968, 10, 2))
            sister = member('Lucy Bennett', 'female', date(1996, 5, 27))
            links = [(grandpa, grandma, 'spouse'), (father, mother, 'spouse'),
                     (grandpa, father, 'parent'), (grandma, father, 'parent'),
                     (father, me_member, 'parent'), (mother, me_member, 'parent'),
                     (father, sister, 'parent'), (mother, sister, 'parent')]
            for a, b, kind in links:
                if kind == 'spouse' and a.pk > b.pk:
                    a, b = b, a
                FamilyRelation.objects.get_or_create(owner=me, from_member=a, to_member=b, kind=kind)

        # Chats: (name or '' for one-to-one, members, [(sender, text, minutes ago)], unread for me)
        chats = [
            ('', [me, sarah], [
                (sarah, 'Hi! Did you see the photos from the lake?', 190),
                (me, 'Yes, they are beautiful. Grandma would have loved them.', 185),
                (sarah, 'I am making a small album for everyone.', 30),
                (sarah, 'Can you send me the treehouse picture too?', 12),
            ], 2),
            ('', [me, michael], [
                (michael, 'Thanks for coming to the concert planning call.', 600),
                (me, 'Of course. Let me know how I can help with the hall.', 590),
                (michael, 'Will do, I will send the details this week.', 580),
            ], 0),
            ('', [me, emily], [
                (me, 'Your garden post made my day.', 1500),
                (emily, 'Thank you! The roses are still blooming.', 45),
            ], 1),
            ('Bennett Family', [me, sarah, emily, david], [
                (me, 'Welcome everyone! Let us plan the remembrance gathering here.', 2900),
                (sarah, 'I can bring the photo boards.', 2880),
                (david, 'I will handle the chairs and the tea.', 2860),
                (emily, 'I will put together a small playlist of his favourite songs.', 70),
                (david, 'Sounds perfect. See you all on the 31st.', 5),
            ], 2),
        ]
        for name, members, msgs, unread in chats:
            ids = sorted(u.pk for u in members)
            room = next((r for r in ChatRoom.objects.filter(participants=me, name=name, is_group=bool(name))
                         if sorted(r.participants.values_list('pk', flat=True)) == ids), None)
            if room is None:
                room = ChatRoom.objects.create(is_group=bool(name), name=name, admin=me if name else None,
                                               bio='Planning and memories for Grandpa Harold.' if name else '')
                room.participants.add(*members)
                if name:
                    room.photo.save('bennett_family.jpg', ContentFile(landscape('family', (600, 600), seed=7)), save=True)
            if room.messages.exists():
                continue
            # bulk_create skips the message signal (no pushes or bell entries).
            created = Message.objects.bulk_create(
                [Message(room=room, sender=u, content=text, is_read=False) for u, text, _ in msgs])
            for msg, (_, _, ago) in zip(created, msgs):
                Message.objects.filter(pk=msg.pk).update(timestamp=now - timedelta(minutes=ago))
            # Everything except the last [unread] messages from others counts as read by me.
            from_others = [ago for u, _, ago in msgs if u != me]
            read_until = now
            if unread:
                read_until = now - timedelta(minutes=sorted(from_others)[unread - 1]) - timedelta(seconds=30)
            RoomReadState.objects.update_or_create(room=room, user=me, defaults={'last_read_at': read_until})
            Message.objects.filter(room=room, timestamp__lte=read_until).update(is_read=True)

        self.stdout.write(self.style.SUCCESS(
            f'Home feed seeded for {me.email}: {len(friends)} friends, {len(posts)} posts, 3 memorials, {len(memory_specs)} memories, {len(event_specs)} events, {len(condolences)} condolences, tributes, {len(chats)} chats. '
            f'Demo friends log in with password "{DEMO_PASSWORD}".'
        ))
