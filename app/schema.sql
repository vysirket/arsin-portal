-- Arsin OSB Yatırımcı Portalı — veritabanı şeması (v1)

CREATE TABLE IF NOT EXISTS kullanici (
    id            serial PRIMARY KEY,
    kullanici_adi text NOT NULL UNIQUE,
    ad_soyad      text NOT NULL,
    parola_hash   text NOT NULL,
    rol           text NOT NULL DEFAULT 'personel' CHECK (rol IN ('yonetici','personel','salt_okuma')),
    aktif         boolean NOT NULL DEFAULT true,
    olusturma     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sektor (
    id      serial PRIMARY KEY,
    nace    text,              -- NACE bölüm kodu (ör. 10)
    ad      text NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS firma (
    id                  serial PRIMARY KEY,
    eski_sira_no        integer,               -- Access'teki "Firma Sira No"
    kisa_ad             text,
    unvan               text NOT NULL,
    durum               text NOT NULL DEFAULT 'belirsiz'
                        CHECK (durum IN ('proje','insaat','uretimde','durdu','belirsiz')),
    sektor_id           integer REFERENCES sektor(id),
    uretim_konusu       text,
    -- iletişim
    adres1 text, adres2 text, sehir text, posta_kodu text, ulke text,
    telefon1 text, telefon2 text, fax text, eposta text, web text,
    -- vergi / kuruluş
    vergi_dairesi text, vergi_no text, kurulus text,
    -- istihdam
    calisan_sayisi integer, kadin_calisan integer, universite_mezunu integer, engelli_calisan integer,
    -- kalite / kapasite / dış ticaret
    kalite_belgesi_var boolean NOT NULL DEFAULT false,
    kalite_belgeleri text, uretim_kapasitesi text, kapasite_kullanim text,
    ihracat_ulkeler text, ihracat_tutari_usd numeric(16,2), ihrac_mallar text,
    ithalat_ulkeler text, ithalat_tutari text, ithal_mallar text, makine_ithalat_ulkeler text,
    -- abonelikler
    elektrik_abone_no text, su_abone_no text, dogalgaz_abone_no text,
    -- izin / ruhsat / çevre
    isyeri_ruhsati boolean NOT NULL DEFAULT false,
    yapi_ruhsati boolean NOT NULL DEFAULT false,
    yapi_kullanma_izni boolean NOT NULL DEFAULT false,
    baglanti_izni boolean NOT NULL DEFAULT false,
    yapi_kayit_belgesi boolean NOT NULL DEFAULT false,
    imara_aykiri boolean NOT NULL DEFAULT false,
    on_aritma_gerekli boolean NOT NULL DEFAULT false,
    kaldirim_isgali boolean NOT NULL DEFAULT false,
    kuyu_suyu boolean NOT NULL DEFAULT false,
    yesil_alan_kiralik boolean NOT NULL DEFAULT false,
    cevre_danismani text,
    geri_donusum_firmasi text,
    -- borç (firma geneli; Access'teki serbest alanlar)
    guncel_borc numeric(14,2),
    -- notlar
    talep_gorusme_notu text,
    not_ text,
    son_gorusme date,
    son_guncelleme date,
    -- yatırımcı portalı (v3) — parola düz metin olarak TAŞINMAZ
    portal_kullanici text,
    portal_parola_hash text,
    -- izlenebilirlik
    birlesen_kayitlar text,  -- Access'te ayrı satır olup birleştirilen kayıtlar
    olusturma timestamptz NOT NULL DEFAULT now(),
    guncelleme timestamptz NOT NULL DEFAULT now(),
    guncelleyen text
);
CREATE INDEX IF NOT EXISTS firma_unvan_idx ON firma (lower(unvan));

CREATE TABLE IF NOT EXISTS yetkili (
    id        serial PRIMARY KEY,
    firma_id  integer NOT NULL REFERENCES firma(id) ON DELETE CASCADE,
    ad_soyad  text NOT NULL,
    gorev     text,
    telefon   text,
    eposta    text,
    sira      integer NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS parsel (
    id              serial PRIMARY KEY,
    firma_id        integer NOT NULL REFERENCES firma(id) ON DELETE CASCADE,
    ada             text,
    parsel          text,
    pafta           text,
    adres_kodu      text,
    alan_m2         numeric(12,2),
    kapali_alan_m2  numeric(12,2),
    kullanim        text NOT NULL DEFAULT 'malik' CHECK (kullanim IN ('malik','kiraci')),
    kiralayan       text,
    tapu_alindi     boolean NOT NULL DEFAULT false,
    m2_birim_fiyat  numeric(10,2),
    yillik_borc     numeric(14,2),
    aylik_borc      numeric(14,2)
);
CREATE INDEX IF NOT EXISTS parsel_firma_idx ON parsel (firma_id);

-- OSB'ler, odalar, devlet kurumları, bağlantılı firmalar: tek tablo
CREATE TABLE IF NOT EXISTS kurum (
    id serial PRIMARY KEY,
    tur text NOT NULL,      -- 'OSB', 'Teşvikli OSB', 'Sanayi ve Ticaret Odası', 'Devlet Kurumu', 'Bağlantılı Firma'
    ad text NOT NULL, yetkili text, telefon1 text, telefon2 text, fax text,
    eposta text, web text, adres text, sehir text, posta_kodu text, aciklama text
);

-- Protokol, basın, yönetim kurulu, huzur hakları: tek kişi tablosu + gruplar
CREATE TABLE IF NOT EXISTS kisi (
    id serial PRIMARY KEY,
    ad_soyad text NOT NULL, unvan text, kurum text, adres text, sehir text,
    gruplar text[] NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS rehber (
    id serial PRIMARY KEY,
    firma_adi text, kisi_adi text, telefon1 text, telefon2 text, telefon3 text,
    fax1 text, fax2 text, eposta text, web text, not_ text
);

CREATE TABLE IF NOT EXISTS egitim (
    id serial PRIMARY KEY,
    kayit_tarihi date, baslangic date, bitis date,
    firma_adi text, konu text, katilimci_sayisi integer,
    egiticiler text, telefonlar text, eposta text, aciklama text
);

CREATE TABLE IF NOT EXISTS degisiklik_kaydi (
    id serial PRIMARY KEY,
    zaman timestamptz NOT NULL DEFAULT now(),
    kullanici text NOT NULL,
    tablo text NOT NULL,
    kayit_id integer NOT NULL,
    alan text NOT NULL,
    eski text, yeni text
);

-- v2 (müşteri gereksinimleri, Kasım 2026)
ALTER TABLE firma ADD COLUMN IF NOT EXISTS nace_kodu text;
ALTER TABLE firma ADD COLUMN IF NOT EXISTS ticaret_sicil_no text;
ALTER TABLE firma ADD COLUMN IF NOT EXISTS cevre_danismani_var boolean NOT NULL DEFAULT false;
ALTER TABLE firma ADD COLUMN IF NOT EXISTS geri_donusum_var boolean NOT NULL DEFAULT false;
ALTER TABLE firma ADD COLUMN IF NOT EXISTS ithalat_tutari_usd numeric(16,2);

-- Yıllara göre firma verileri (geçmişe dönük raporlama ve grafikler)
CREATE TABLE IF NOT EXISTS firma_yillik (
    firma_id            integer NOT NULL REFERENCES firma(id) ON DELETE CASCADE,
    yil                 integer NOT NULL CHECK (yil BETWEEN 1990 AND 2100),
    calisan_sayisi      integer,
    kadin_calisan       integer,
    universite_mezunu   integer,
    engelli_calisan     integer,
    ihracat_tutari_usd  numeric(16,2),
    ithalat_tutari_usd  numeric(16,2),
    kapasite_kullanim   text,
    kaynak              text,          -- 'Access aktarımı', 'Firma kartı', 'Excel yükleme'
    guncelleme          timestamptz NOT NULL DEFAULT now(),
    guncelleyen         text,
    PRIMARY KEY (firma_id, yil)
);

-- ============================================================
-- v3: İdari İşler — personel izinleri ve sözleşme takibi (Aralık 2026)
-- ============================================================
ALTER TABLE kullanici DROP CONSTRAINT IF EXISTS kullanici_rol_check;
ALTER TABLE kullanici ADD CONSTRAINT kullanici_rol_check CHECK (rol IN ('yonetici','personel','salt_okuma','calisan'));
ALTER TABLE kullanici ADD COLUMN IF NOT EXISTS eposta text;
ALTER TABLE kullanici ADD COLUMN IF NOT EXISTS izin_rol text CHECK (izin_rol IN ('asistan','mudur'));
ALTER TABLE kullanici ADD COLUMN IF NOT EXISTS sozlesme_yetki boolean NOT NULL DEFAULT false;
ALTER TABLE kullanici ADD COLUMN IF NOT EXISTS parola_degistir boolean NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS personel (
    id                  serial PRIMARY KEY,
    ad_soyad            text NOT NULL,
    tc_no               text,
    gorev               text,
    birim               text,
    ise_giris           date NOT NULL,
    dogum_tarihi        date,
    birim_sorumlusu_id  integer REFERENCES personel(id) ON DELETE SET NULL,
    telefon             text,
    eposta              text,
    adres               text,
    izin_duzeltme       numeric(6,1) NOT NULL DEFAULT 0,   -- elle devir/düzeltme (+/- gün)
    aktif               boolean NOT NULL DEFAULT true,
    ayrilis_tarihi      date,
    notlar              text,
    olusturma           timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE kullanici ADD COLUMN IF NOT EXISTS personel_id integer REFERENCES personel(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS tatil (
    tarih   date PRIMARY KEY,
    ad      text NOT NULL,
    yarim   boolean NOT NULL DEFAULT false     -- arife: öğleden sonra tatil
);

CREATE TABLE IF NOT EXISTS izin (
    id               serial PRIMARY KEY,
    personel_id      integer NOT NULL REFERENCES personel(id) ON DELETE CASCADE,
    tur              text NOT NULL DEFAULT 'yillik' CHECK (tur IN ('yillik','mazeret','ucretsiz','raporlu','diger')),
    baslangic        date NOT NULL,
    bitis            date,
    gun              numeric(5,1) NOT NULL DEFAULT 0,
    cikis_saati      text,
    donus_saati      text,
    neden            text,                    -- mazeret nedeni / açıklama
    izin_adresi      text,
    izin_telefonu    text,
    durum            text NOT NULL DEFAULT 'birim' CHECK (durum IN ('birim','asistan','mudur','onaylandi','reddedildi','iptal')),
    kaynak           text NOT NULL DEFAULT 'sistem',  -- 'sistem' | 'Excel aktarımı' | 'elle giriş'
    talep_eden       text,
    talep_zamani     timestamptz NOT NULL DEFAULT now(),
    birim_onaylayan  text,
    birim_zamani     timestamptz,
    hazirlayan       text,
    hazirlama_zamani timestamptz,
    mudur_onaylayan  text,
    mudur_zamani     timestamptz,
    red_nedeni       text,
    evrak_sayi       text
);
CREATE INDEX IF NOT EXISTS izin_personel_idx ON izin (personel_id, baslangic);

CREATE TABLE IF NOT EXISTS izin_hareket (
    id        serial PRIMARY KEY,
    izin_id   integer NOT NULL REFERENCES izin(id) ON DELETE CASCADE,
    zaman     timestamptz NOT NULL DEFAULT now(),
    kullanici text NOT NULL,
    islem     text NOT NULL,
    not_      text
);

CREATE TABLE IF NOT EXISTS sozlesme (
    id                serial PRIMARY KEY,
    taraf_turu        text NOT NULL DEFAULT 'tedarikci' CHECK (taraf_turu IN ('firma','tedarikci','kurum')),
    firma_id          integer REFERENCES firma(id) ON DELETE SET NULL,
    karsi_taraf       text NOT NULL,
    hizmet_turu       text,
    konu              text,
    sozlesme_no       text,
    baslangic         date,
    bitis             date,
    otomatik_yenileme boolean NOT NULL DEFAULT false,
    bedel             numeric(16,2),
    para_birimi       text NOT NULL DEFAULT 'TL',
    kdv_dahil         boolean NOT NULL DEFAULT false,
    odeme_yonu        text NOT NULL DEFAULT 'odeme' CHECK (odeme_yonu IN ('odeme','tahsilat')),
    odeme_periyodu    text NOT NULL DEFAULT 'aylik' CHECK (odeme_periyodu IN ('tek','aylik','3aylik','6aylik','yillik','diger')),
    odeme_tutari      numeric(16,2),
    odeme_gunu        integer CHECK (odeme_gunu BETWEEN 1 AND 31),
    teminat_tutari    numeric(16,2),
    teminat_iade      boolean NOT NULL DEFAULT false,
    sorumlu           text,
    hatirlatma_gun    integer NOT NULL DEFAULT 30,
    durum             text NOT NULL DEFAULT 'aktif' CHECK (durum IN ('aktif','feshedildi','tamamlandi')),
    notlar            text,
    olusturma         timestamptz NOT NULL DEFAULT now(),
    guncelleyen       text
);

CREATE TABLE IF NOT EXISTS sozlesme_odeme (
    id            serial PRIMARY KEY,
    sozlesme_id   integer NOT NULL REFERENCES sozlesme(id) ON DELETE CASCADE,
    vade          date NOT NULL,
    tutar         numeric(16,2),
    odendi        boolean NOT NULL DEFAULT false,
    odeme_tarihi  date,
    aciklama      text
);
CREATE INDEX IF NOT EXISTS sozlesme_odeme_vade_idx ON sozlesme_odeme (vade) WHERE NOT odendi;

CREATE TABLE IF NOT EXISTS belge (
    id          serial PRIMARY KEY,
    tablo       text NOT NULL CHECK (tablo IN ('izin','sozlesme')),
    kayit_id    integer NOT NULL,
    dosya_adi   text NOT NULL,
    yol         text NOT NULL,
    boyut       integer,
    aciklama    text,
    yukleyen    text,
    yukleme     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS belge_kayit_idx ON belge (tablo, kayit_id);

CREATE TABLE IF NOT EXISTS ayar (
    anahtar text PRIMARY KEY,
    deger   text
);

INSERT INTO tatil (tarih, ad, yarim) VALUES
 ('2025-01-01','Yılbaşı',false),('2025-03-29','Ramazan Bayramı arifesi',true),('2025-03-30','Ramazan Bayramı',false),('2025-03-31','Ramazan Bayramı',false),('2025-04-01','Ramazan Bayramı',false),
 ('2025-04-23','Ulusal Egemenlik ve Çocuk Bayramı',false),('2025-05-01','Emek ve Dayanışma Günü',false),('2025-05-19','Atatürk''ü Anma, Gençlik ve Spor Bayramı',false),
 ('2025-06-05','Kurban Bayramı arifesi',true),('2025-06-06','Kurban Bayramı',false),('2025-06-07','Kurban Bayramı',false),('2025-06-08','Kurban Bayramı',false),('2025-06-09','Kurban Bayramı',false),
 ('2025-07-15','Demokrasi ve Milli Birlik Günü',false),('2025-08-30','Zafer Bayramı',false),('2025-10-28','Cumhuriyet Bayramı arifesi',true),('2025-10-29','Cumhuriyet Bayramı',false),
 ('2026-01-01','Yılbaşı',false),('2026-03-19','Ramazan Bayramı arifesi',true),('2026-03-20','Ramazan Bayramı',false),('2026-03-21','Ramazan Bayramı',false),('2026-03-22','Ramazan Bayramı',false),
 ('2026-04-23','Ulusal Egemenlik ve Çocuk Bayramı',false),('2026-05-01','Emek ve Dayanışma Günü',false),('2026-05-19','Atatürk''ü Anma, Gençlik ve Spor Bayramı',false),
 ('2026-05-26','Kurban Bayramı arifesi',true),('2026-05-27','Kurban Bayramı',false),('2026-05-28','Kurban Bayramı',false),('2026-05-29','Kurban Bayramı',false),('2026-05-30','Kurban Bayramı',false),
 ('2026-07-15','Demokrasi ve Milli Birlik Günü',false),('2026-08-30','Zafer Bayramı',false),('2026-10-28','Cumhuriyet Bayramı arifesi',true),('2026-10-29','Cumhuriyet Bayramı',false),
 ('2027-01-01','Yılbaşı',false),('2027-03-08','Ramazan Bayramı arifesi',true),('2027-03-09','Ramazan Bayramı',false),('2027-03-10','Ramazan Bayramı',false),('2027-03-11','Ramazan Bayramı',false),
 ('2027-04-23','Ulusal Egemenlik ve Çocuk Bayramı',false),('2027-05-01','Emek ve Dayanışma Günü',false),('2027-05-15','Kurban Bayramı arifesi',true),('2027-05-16','Kurban Bayramı',false),
 ('2027-05-17','Kurban Bayramı',false),('2027-05-18','Kurban Bayramı',false),('2027-05-19','Kurban Bayramı / Atatürk''ü Anma, Gençlik ve Spor Bayramı',false),
 ('2027-07-15','Demokrasi ve Milli Birlik Günü',false),('2027-08-30','Zafer Bayramı',false),('2027-10-28','Cumhuriyet Bayramı arifesi',true),('2027-10-29','Cumhuriyet Bayramı',false)
ON CONFLICT (tarih) DO NOTHING;

INSERT INTO ayar (anahtar, deger) VALUES
 ('kurum_adi', 'TRABZON ARSİN ORGANİZE SANAYİ BÖLGESİ'),
 ('mudur_unvan', 'Bölge Müdürü'),
 ('mudur_adi', ''),
 ('hatirlatma_eposta', ''),
 ('on_yazi', 'Bölge Müdürlüğümüzde {gorev} olarak görev yapan {ad_soyad}, {bas} – {bit} tarihleri arasında {gun} iş günü yıllık ücretli izin kullanmak istemektedir.

Personelin {bugun} tarihi itibarıyla {kalan_once} gün yıllık izin hakkı bulunmakta olup talep edilen izin kullanıldığında {kalan_sonra} gün izin hakkı kalacaktır. Birim sorumlusu talebi uygun görmüştür.

İlgili yıllık izin talep formu ekte sunulmuştur. Bilgilerinize ve gereğini arz ederim.')
ON CONFLICT (anahtar) DO NOTHING;

-- ===================== v4: sözleşme kalemleri, artışlar, ödeme kapatma ayrıntıları =====================
-- Bir sözleşmede birden çok bedel kalemi olabilir: ana sözleşme bedeli, yıllık bakım, servis, lisans...
-- Her kalemin kendi tutarı, ödeme periyodu ve artış kuralı vardır.
CREATE TABLE IF NOT EXISTS sozlesme_kalem (
    id            serial PRIMARY KEY,
    sozlesme_id   integer NOT NULL REFERENCES sozlesme(id) ON DELETE CASCADE,
    sira          integer NOT NULL DEFAULT 0,
    ad            text NOT NULL,
    tur           text NOT NULL DEFAULT 'ana' CHECK (tur IN ('ana','bakim','servis','lisans','kira','diger')),
    tutar         numeric(16,2) NOT NULL,            -- ilk dönem (artışsız) tutarı
    periyot       text NOT NULL DEFAULT 'tek' CHECK (periyot IN ('tek','aylik','3aylik','6aylik','yillik')),
    ilk_vade      date NOT NULL,
    son_vade      date,                              -- boşsa sözleşme bitişi
    odeme_gunu    integer CHECK (odeme_gunu BETWEEN 1 AND 31),
    artis_turu    text NOT NULL DEFAULT 'yok' CHECK (artis_turu IN ('yok','oran','tutar','tufe','ufe','tufe_ufe')),
    artis_degeri  numeric(10,2),                     -- oran: %, tutar: TL, endeks: tahmini %
    artis_ek      numeric(6,2),                      -- endekse eklenen puan (ör. TÜFE + 2)
    artis_tarihi  date,                              -- ilk artışın uygulanacağı tarih; sonra her yıl aynı gün
    notlar        text
);
CREATE INDEX IF NOT EXISTS sozlesme_kalem_s_idx ON sozlesme_kalem (sozlesme_id);

-- Endeksli kalemlerde gerçekleşen oran (ör. yıllık TÜFE) girildiğinde ya da elle artış uygulandığında
CREATE TABLE IF NOT EXISTS sozlesme_artis (
    id          serial PRIMARY KEY,
    kalem_id    integer NOT NULL REFERENCES sozlesme_kalem(id) ON DELETE CASCADE,
    tarih       date NOT NULL,                       -- artışın geçerli olduğu tarih
    oran        numeric(10,4),                       -- % (tutar türünde NULL)
    tutar       numeric(16,2),                       -- sabit tutar artışı
    aciklama    text,
    kullanici   text,
    zaman       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (kalem_id, tarih)
);

ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS kalem_id      integer REFERENCES sozlesme_kalem(id) ON DELETE SET NULL;
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS plan          boolean NOT NULL DEFAULT false;
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS tahmini       boolean NOT NULL DEFAULT false;
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS odenen_tutar  numeric(16,2);
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS fatura_no     text;
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS fatura_tarihi date;
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS odeme_sekli   text;
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS dekont_no     text;
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS kapatan       text;
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS kapatma_zamani timestamptz;

CREATE TABLE IF NOT EXISTS sozlesme_odeme_hareket (
    id         serial PRIMARY KEY,
    odeme_id   integer NOT NULL REFERENCES sozlesme_odeme(id) ON DELETE CASCADE,
    zaman      timestamptz NOT NULL DEFAULT now(),
    kullanici  text,
    islem      text NOT NULL,
    detay      text
);

-- Belge tablosu ödeme satırlarına da (fatura/dekont) bağlanabilir
DO $$ BEGIN
  ALTER TABLE belge DROP CONSTRAINT IF EXISTS belge_tablo_check;
  ALTER TABLE belge ADD CONSTRAINT belge_tablo_check CHECK (tablo IN ('izin','sozlesme','sozlesme_odeme'));
END $$;
ALTER TABLE belge ADD COLUMN IF NOT EXISTS tur text;   -- sözleşme belgesi türü: sozlesme / ek / fatura / diger

-- v3'te tek tutar/periyotla girilmiş sözleşmeleri kaleme dönüştür (bir kez)
INSERT INTO sozlesme_kalem (sozlesme_id, ad, tur, tutar, periyot, ilk_vade, odeme_gunu)
SELECT s.id, 'Sözleşme bedeli', 'ana', s.odeme_tutari, s.odeme_periyodu, s.baslangic, s.odeme_gunu
FROM sozlesme s
WHERE s.odeme_tutari IS NOT NULL AND s.baslangic IS NOT NULL AND s.odeme_periyodu <> 'diger'
  AND NOT EXISTS (SELECT 1 FROM sozlesme_kalem k WHERE k.sozlesme_id = s.id);
UPDATE sozlesme_odeme o SET kalem_id = k.id, plan = (o.aciklama LIKE 'Plan%')
FROM sozlesme_kalem k WHERE k.sozlesme_id = o.sozlesme_id AND o.kalem_id IS NULL
  AND (SELECT count(*) FROM sozlesme_kalem k2 WHERE k2.sozlesme_id = o.sozlesme_id) = 1;
UPDATE sozlesme_odeme SET odenen_tutar = tutar WHERE odendi AND odenen_tutar IS NULL;
-- Plan satırının ilk planlandığı vade (elle tarihi değiştirilen taksit, plan yenilenince tekrar üretilmesin)
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS plan_vade date;
UPDATE sozlesme_odeme SET plan_vade = vade WHERE plan_vade IS NULL AND kalem_id IS NOT NULL;

-- ===================== v5: döviz ve elle artış =====================
ALTER TABLE sozlesme_kalem ADD COLUMN IF NOT EXISTS para_birimi   text;            -- boşsa sözleşmenin para birimi
ALTER TABLE sozlesme_kalem ADD COLUMN IF NOT EXISTS artis_baz_kur numeric(14,4);   -- dövize endeksli artışta başlangıç kuru
DO $$ BEGIN
  ALTER TABLE sozlesme_kalem DROP CONSTRAINT IF EXISTS sozlesme_kalem_artis_turu_check;
  ALTER TABLE sozlesme_kalem ADD CONSTRAINT sozlesme_kalem_artis_turu_check
    CHECK (artis_turu IN ('yok','oran','tutar','tufe','ufe','tufe_ufe','elle','doviz_usd','doviz_eur'));
END $$;
ALTER TABLE sozlesme_artis ADD COLUMN IF NOT EXISTS kur  numeric(14,4);            -- dövize endeksli artışta o tarihteki kur
ALTER TABLE sozlesme_artis ADD COLUMN IF NOT EXISTS not_ text;
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS para_birimi text;
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS kur         numeric(14,4);     -- dövizli ödemede ödeme günü kuru
ALTER TABLE sozlesme_odeme ADD COLUMN IF NOT EXISTS odenen_tl   numeric(16,2);
UPDATE sozlesme_odeme o SET para_birimi = s.para_birimi FROM sozlesme s WHERE s.id = o.sozlesme_id AND o.para_birimi IS NULL;

-- ===================== v6: birim amiri talep açar, müdür izni Yönetim Kurulu onayına =====================
ALTER TABLE personel ADD COLUMN IF NOT EXISTS kademe text NOT NULL DEFAULT 'personel';
DO $$ BEGIN
  ALTER TABLE personel DROP CONSTRAINT IF EXISTS personel_kademe_check;
  ALTER TABLE personel ADD CONSTRAINT personel_kademe_check CHECK (kademe IN ('personel','birim_amiri','mudur'));
  ALTER TABLE izin DROP CONSTRAINT IF EXISTS izin_durum_check;
  ALTER TABLE izin ADD CONSTRAINT izin_durum_check CHECK (durum IN ('birim','asistan','mudur','yk','evrak','onaylandi','reddedildi','iptal'));
END $$;
INSERT INTO ayar (anahtar, deger) VALUES
 ('on_yazi_mudur', 'Bölge Müdürümüz {ad_soyad}, {bas} – {bit} tarihleri arasında {gun} iş günü yıllık ücretli izin kullanmak istemektedir.

Bölge Müdürümüzün {bugun} tarihi itibarıyla {kalan_once} gün yıllık izin hakkı bulunmakta olup talep edilen izin kullanıldığında {kalan_sonra} gün izin hakkı kalacaktır.

İlgili yıllık izin talep formu ekte sunulmuştur. Bilgilerinize ve onaylarınıza arz ederim.')
ON CONFLICT (anahtar) DO NOTHING;

-- ===================== v7: izin talebini kim açar =====================
-- amir: talebi birim amiri açar (saha personeli) · kendisi: personel kendisi açar, birim amiri onaylar
ALTER TABLE personel ADD COLUMN IF NOT EXISTS talep_acan text NOT NULL DEFAULT 'kendisi';
DO $$ BEGIN
  ALTER TABLE personel DROP CONSTRAINT IF EXISTS personel_talep_acan_check;
  ALTER TABLE personel ADD CONSTRAINT personel_talep_acan_check CHECK (talep_acan IN ('amir','kendisi'));
END $$;

-- ===================== v8: birimler, düzenlenebilir izin formları =====================
CREATE TABLE IF NOT EXISTS birim (
    id     serial PRIMARY KEY,
    ad     text NOT NULL UNIQUE,
    sira   integer NOT NULL DEFAULT 0,
    aktif  boolean NOT NULL DEFAULT true
);
INSERT INTO birim (ad, sira) VALUES
 ('Bölge Müdürlüğü', 1), ('İmar ve Ruhsat Birimi', 2), ('Elektrik Dağıtım Birimi', 3), ('Fen İşleri Birimi', 4),
 ('Proje ve Eğitim Birimi', 5), ('Sekreterlik ve Evrak Kayıt Birimi', 6), ('Basın Birimi', 7), ('Muhasebe Birimi', 8)
ON CONFLICT (ad) DO NOTHING;
INSERT INTO birim (ad, sira) SELECT DISTINCT birim, 50 FROM personel WHERE birim IS NOT NULL AND birim <> '' ON CONFLICT (ad) DO NOTHING;

-- FR.27 / FR.28 düzenlenebilir şablonları (her kayıt bir sürüm; en son kayıt kullanılır)
CREATE TABLE IF NOT EXISTS form_sablon (
    id        serial PRIMARY KEY,
    kod       text NOT NULL CHECK (kod IN ('fr27','fr28')),
    html      text NOT NULL,
    kaydeden  text,
    zaman     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS form_sablon_kod_idx ON form_sablon (kod, zaman DESC);

-- ===================== v9: sekreterya evrak aşaması, uygulama içi bildirimler, dilekçe =====================
-- Akış: birim (birim amiri) → mudur (Bölge Müdürü) | yk (müdürün kendi izni) → evrak (sekreterya imzalı evrakı yükler) → onaylandi
DO $$ BEGIN
  ALTER TABLE izin DROP CONSTRAINT IF EXISTS izin_durum_check;
  ALTER TABLE izin ADD CONSTRAINT izin_durum_check CHECK (durum IN ('birim','asistan','mudur','yk','evrak','onaylandi','reddedildi','iptal'));
END $$;
-- eski "yönetici asistanında" bekleyenler müdür (ya da YK) onayına alınır
UPDATE izin i SET durum = CASE WHEN p.kademe = 'mudur' THEN 'yk' ELSE 'mudur' END
FROM personel p WHERE p.id = i.personel_id AND i.durum = 'asistan';
ALTER TABLE izin ADD COLUMN IF NOT EXISTS talep_eden_id integer REFERENCES kullanici(id) ON DELETE SET NULL;
ALTER TABLE izin ADD COLUMN IF NOT EXISTS evrak_tamamlayan text;
ALTER TABLE izin ADD COLUMN IF NOT EXISTS evrak_zamani timestamptz;

CREATE TABLE IF NOT EXISTS bildirim (
    id           serial PRIMARY KEY,
    kullanici_id integer NOT NULL REFERENCES kullanici(id) ON DELETE CASCADE,
    metin        text NOT NULL,
    link         text,
    tur          text NOT NULL DEFAULT 'bilgi',     -- onay / red / bilgi
    olusturma    timestamptz NOT NULL DEFAULT now(),
    okundu       boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS bildirim_okunmamis_idx ON bildirim (kullanici_id) WHERE NOT okundu;

DO $$ BEGIN
  ALTER TABLE form_sablon DROP CONSTRAINT IF EXISTS form_sablon_kod_check;
  ALTER TABLE form_sablon ADD CONSTRAINT form_sablon_kod_check CHECK (kod IN ('fr27','fr28','dilekce'));
END $$;
-- şablon yapısı değiştiğinde eski kayıtlar kullanılmaz (geçmişte kalır)
ALTER TABLE form_sablon ADD COLUMN IF NOT EXISTS surum integer NOT NULL DEFAULT 1;

-- ===================== v10: amiri Bölge Müdürü olanlarda tek onay =====================
-- Birim amiri aşamasında bekleyen ve amiri Bölge Müdürü olan talepler doğrudan müdür onayına alınır
UPDATE izin i SET durum='mudur'
FROM personel p
WHERE p.id=i.personel_id AND i.durum='birim' AND p.birim_sorumlusu_id IS NOT NULL
  AND EXISTS (SELECT 1 FROM personel a WHERE a.id=p.birim_sorumlusu_id AND (a.kademe='mudur'
              OR EXISTS (SELECT 1 FROM kullanici k WHERE k.personel_id=a.id AND k.aktif AND k.izin_rol='mudur')));

-- ===================== v11: müdür kendi iznini sistemde onaylar, evrak YK imzasına çıkar =====================
-- Henüz Bölge Müdürü sistem onayı almamış 'yk' kayıtları müdür onayına döner (evrak ancak sistem onayından sonra yüklenir)
UPDATE izin SET durum='mudur' WHERE durum='yk' AND mudur_zamani IS NULL;
