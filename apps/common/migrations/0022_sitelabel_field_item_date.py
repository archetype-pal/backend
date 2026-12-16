from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('common', '0021_append_locus_column'),
    ]

    operations = [
        migrations.AlterField(
            model_name='sitelabel',
            name='key',
            field=models.CharField(choices=[('historicalItem', 'Historical Item'), ('catalogueNumber', 'Catalogue Number'), ('position', 'Position'), ('date', 'Date'), ('appManuscripts', 'App Name: Manuscripts'), ('fieldHairType', 'Field: Hair Type'), ('fieldShelfmark', 'Field: Shelfmark'), ('fieldDateMinWeight', 'Field: Date Min Weight'), ('fieldDateMaxWeight', 'Field: Date Max Weight'), ('fieldItemDate', 'Field: Item Date'), ('searchCategoryImages', 'Search Category: Images'), ('searchCategoryScribes', 'Search Category: Scribes'), ('searchCategoryHands', 'Search Category: Hands'), ('searchCategoryGraphs', 'Search Category: Graphs'), ('searchCategoryTexts', 'Search Category: Texts'), ('searchCategoryClauses', 'Search Category: Clauses'), ('searchCategoryPeople', 'Search Category: People'), ('searchCategoryPlaces', 'Search Category: Places'), ('siteTitle', 'Site Title'), ('siteTagline', 'Site Tagline'), ('footerLine1', 'Footer Line 1'), ('footerLine2', 'Footer Line 2'), ('footerBottomLine', 'Footer Bottom Line'), ('siteDescription', 'Site Description'), ('homeHeroEyebrow', 'Home: Hero Eyebrow'), ('homeHeroTitle', 'Home: Hero Title'), ('homeHeroTitleEmphasis', 'Home: Hero Title (Emphasised Line)'), ('homeHeroSubtitle', 'Home: Hero Subtitle'), ('homeAboutUrl', 'Home: About the Project Link'), ('homeCardManuscriptsTitle', 'Home: Manuscripts Card Title'), ('homeCardManuscriptsDesc', 'Home: Manuscripts Card Description'), ('homeCardHandsTitle', 'Home: Hands Card Title'), ('homeCardHandsDesc', 'Home: Hands Card Description'), ('homeCardContextTitle', 'Home: Context Card Title'), ('homeCardContextDesc', 'Home: Context Card Description'), ('homeContextUrl', 'Home: Context Link'), ('homeQuote', 'Home: Quote'), ('homeQuoteLinkLabel', 'Home: Quote Link Label')], max_length=64, unique=True),
        ),
    ]
