import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:geolocator/geolocator.dart';
import 'package:http/http.dart' as http;
import 'package:latlong2/latlong.dart';
import '../l10n/app_strings.dart';
import '../models/property.dart';
import '../models/property_contact.dart';
import '../models/property_type.dart';
import '../services/api_client.dart';
import '../theme/app_theme.dart';
import 'auth_screen.dart';
import 'chat_screen.dart';

class PropertyDetailsScreen extends StatefulWidget {
  const PropertyDetailsScreen({super.key, required this.property});
  final Property property;
  @override
  State<PropertyDetailsScreen> createState() => _PropertyDetailsScreenState();
}

class _PropertyDetailsScreenState extends State<PropertyDetailsScreen> {
  bool _showContact = false;
  bool _loadingContact = false;
  PropertyContact? _contact;
  String? _contactError;

  bool _showMap = false;
  bool _loadingMap = false;
  String? _mapError;
  LatLng? _userPoint;
  double? _distanceKm;
  List<LatLng> _routePoints = [];

  Future<void> _toggleContact() async {
    if (_showContact) {
      setState(() => _showContact = false);
      return;
    }
    if (!await ensureAuthenticated(context, asSeller: false) || !mounted) return;
    setState(() {
      _loadingContact = true;
      _contactError = null;
    });
    try {
      final contact = await ApiClient.instance.getPropertyContact(widget.property.id);
      if (!mounted) return;
      setState(() {
        _contact = contact;
        _showContact = true;
        _loadingContact = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _contactError = AppStrings.t('contactLoadFailed');
        _loadingContact = false;
      });
    }
  }

  Future<void> _openChat() async {
    if (!await ensureAuthenticated(context, asSeller: false) || !mounted) return;
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => ChatScreen(
          propertyId: widget.property.id,
          otherUserId: widget.property.ownerId,
          otherUserName: _contact?.ownerName ?? widget.property.name,
        ),
      ),
    );
  }

  Future<bool> _ensureLocationPermission() async {
    var permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied) {
      permission = await Geolocator.requestPermission();
    }
    if (permission == LocationPermission.deniedForever || permission == LocationPermission.denied) {
      return false;
    }
    if (!await Geolocator.isLocationServiceEnabled()) {
      return false;
    }
    return true;
  }

  Future<void> _toggleMap() async {
    if (_showMap) {
      setState(() => _showMap = false);
      return;
    }
    setState(() {
      _loadingMap = true;
      _mapError = null;
    });
    try {
      final allowed = await _ensureLocationPermission();
      if (!allowed) {
        setState(() {
          _mapError = AppStrings.t('locationPermNotAllowed');
          _loadingMap = false;
        });
        return;
      }
      final position = await Geolocator.getCurrentPosition();
      final user = LatLng(position.latitude, position.longitude);
      final target = LatLng(widget.property.latitude, widget.property.longitude);
      final distance = const Distance().as(LengthUnit.Kilometer, user, target);

      List<LatLng> route = [];
      try {
        final uri = Uri.parse(
          'https://router.project-osrm.org/route/v1/driving/'
          '${user.longitude},${user.latitude};${target.longitude},${target.latitude}'
          '?overview=full&geometries=geojson',
        );
        final response = await http.get(uri);
        if (response.statusCode == 200) {
          final data = jsonDecode(response.body) as Map<String, dynamic>;
          final routes = data['routes'] as List<dynamic>?;
          if (routes != null && routes.isNotEmpty) {
            final geometry = routes.first['geometry'] as Map<String, dynamic>;
            final coords = geometry['coordinates'] as List<dynamic>;
            route = coords
                .map((c) => LatLng((c as List<dynamic>)[1] as double, (c[0] as num).toDouble()))
                .toList();
          }
        }
      } catch (_) {
        // Route ni ziada tu; tukikosa bado tunaonyesha umbali na alama mbili.
      }

      if (!mounted) return;
      setState(() {
        _userPoint = user;
        _distanceKm = distance;
        _routePoints = route;
        _showMap = true;
        _loadingMap = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _mapError = AppStrings.t('distanceFetchFailed');
        _loadingMap = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final property = widget.property;
    final width = MediaQuery.sizeOf(context).width;
    final isWide = width >= 850;

    return Scaffold(
      appBar: AppBar(title: Text(AppStrings.t('propertyDetailsTitle'), style: const TextStyle(fontWeight: FontWeight.w800))),
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 960),
          child: ListView(children: [
        _PhotoGallery(
          urls: property.photoUrls.map(ApiClient.instance.assetUrl).toList(),
          height: isWide ? 420 : 300,
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 24, 20, 30),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(property.name, style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w900)),
            const SizedBox(height: 8),
            Row(children: [
              Icon(Icons.location_on_outlined, size: 18, color: AppTheme.muted),
              const SizedBox(width: 5),
              Expanded(child: Text(property.locationLabel, style: TextStyle(color: AppTheme.muted))),
            ]),
            const SizedBox(height: 18),
            Text(property.formattedPrice, style: Theme.of(context).textTheme.headlineSmall?.copyWith(color: AppTheme.coral, fontWeight: FontWeight.w900)),
            Text(property.mode == 'rent' ? AppStrings.t('forRent') : AppStrings.t('forSale'), style: TextStyle(color: AppTheme.muted)),
            const SizedBox(height: 22),
            Wrap(spacing: 8, runSpacing: 8, children: [
              Chip(label: Text(PropertyTypes.label(property.type))),
              Chip(label: Text(property.hasWifi ? AppStrings.t('wifiAvailable') : AppStrings.t('noWifi')), avatar: Icon(property.hasWifi ? Icons.wifi : Icons.wifi_off, size: 17)),
            ]),
            const SizedBox(height: 22),
            Text(AppStrings.t('aboutThisHome'), style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w900)),
            const SizedBox(height: 8),
            Text(property.description, style: Theme.of(context).textTheme.bodyLarge?.copyWith(height: 1.5, color: AppTheme.muted)),
            const SizedBox(height: 26),

            // --- Eneo la nyumba: ramani, umbali, na njia bora ---
            OutlinedButton.icon(
              onPressed: _loadingMap ? null : _toggleMap,
              icon: _loadingMap
                  ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                  : Icon(_showMap ? Icons.expand_less_rounded : Icons.map_outlined),
              label: Text(_showMap ? AppStrings.t('hideLocation') : AppStrings.t('viewPropertyLocation')),
            ),
            if (_mapError != null)
              Padding(padding: const EdgeInsets.only(top: 8), child: Text(_mapError!, style: const TextStyle(color: Colors.red))),
            if (_showMap && _userPoint != null) ...[
              const SizedBox(height: 14),
              if (_distanceKm != null)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                  decoration: BoxDecoration(color: AppTheme.mint, borderRadius: BorderRadius.circular(12)),
                  child: Row(children: [
                    const Icon(Icons.social_distance_rounded, size: 20),
                    const SizedBox(width: 8),
                    Text(AppStrings.tParams('distanceFromYou', {'km': _distanceKm!.toStringAsFixed(1)}), style: const TextStyle(fontWeight: FontWeight.w800)),
                  ]),
                ),
              const SizedBox(height: 12),
              SizedBox(
                height: 260,
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(16),
                  child: FlutterMap(
                    options: MapOptions(
                      initialCenter: LatLng(property.latitude, property.longitude),
                      initialZoom: 13,
                    ),
                    children: [
                      TileLayer(urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', userAgentPackageName: 'tz.nyumbamkononi.app'),
                      if (_routePoints.isNotEmpty)
                        PolylineLayer(polylines: [Polyline(points: _routePoints, strokeWidth: 4, color: AppTheme.primary)]),
                      MarkerLayer(markers: [
                        Marker(point: LatLng(property.latitude, property.longitude), width: 44, height: 44, child: Icon(Icons.home, color: AppTheme.coral, size: 36)),
                        Marker(point: _userPoint!, width: 40, height: 40, child: const Icon(Icons.my_location, color: Colors.blue, size: 30)),
                      ]),
                    ],
                  ),
                ),
              ),
            ],
            const SizedBox(height: 26),

            // --- Mmiliki na mawasiliano ---
            Text(AppStrings.t('propertyOwner'), style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w900)),
            const SizedBox(height: 10),
            if (_contactError != null) Text(_contactError!, style: const TextStyle(color: Colors.red)),
            if (!_showContact)
              OutlinedButton.icon(
                onPressed: _loadingContact ? null : _toggleContact,
                icon: _loadingContact
                    ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                    : const Icon(Icons.person_outline_rounded),
                label: Text(AppStrings.t('viewOwnerContact')),
              )
            else if (_contact != null)
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Icon(Icons.person_rounded, size: 18, color: AppTheme.muted),
                  const SizedBox(width: 8),
                  Text(_contact!.ownerName, style: const TextStyle(fontWeight: FontWeight.w800)),
                ]),
                const SizedBox(height: 6),
                Row(children: [
                  Icon(Icons.phone_rounded, size: 18, color: AppTheme.muted),
                  const SizedBox(width: 8),
                  Text(_contact!.ownerPhone),
                ]),
                if (_contact!.ownerEmail != null) ...[
                  const SizedBox(height: 6),
                  Row(children: [
                    Icon(Icons.email_outlined, size: 18, color: AppTheme.muted),
                    const SizedBox(width: 8),
                    Text(_contact!.ownerEmail!),
                  ]),
                ],
                const SizedBox(height: 16),
                ElevatedButton.icon(onPressed: _openChat, icon: const Icon(Icons.chat_bubble_outline_rounded), label: Text(AppStrings.t('sendMessage'))),
              ]),
          ]),
        ),
      ]),
        ),
      ),
    );
  }
}

/// Picha kuu juu, picha ndogo (thumbnails) chini za kuchagua.
class _PhotoGallery extends StatefulWidget {
  const _PhotoGallery({required this.urls, required this.height});
  final List<String> urls;
  final double height;

  @override
  State<_PhotoGallery> createState() => _PhotoGalleryState();
}

class _PhotoGalleryState extends State<_PhotoGallery> {
  final _controller = PageController();
  int _selected = 0;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _select(int index) {
    setState(() => _selected = index);
    _controller.jumpToPage(index);
  }

  Widget _image(String url, BoxFit fit) => Image.network(
        url,
        fit: fit,
        errorBuilder: (_, __, ___) => ColoredBox(
          color: AppTheme.sand,
          child: const Center(child: Icon(Icons.home_work_outlined)),
        ),
      );

  /// Inafungua picha kwenye skrini nzima, yenye uwezo wa kukuza (zoom).
  void _openFullView() {
    Navigator.push(
      context,
      MaterialPageRoute<void>(
        builder: (_) => Scaffold(
          backgroundColor: Colors.black,
          appBar: AppBar(
            backgroundColor: Colors.black,
            foregroundColor: Colors.white,
            iconTheme: const IconThemeData(color: Colors.white),
          ),
          body: InteractiveViewer(
            maxScale: 4,
            child: SizedBox.expand(
              child: _image(widget.urls[_selected], BoxFit.contain),
            ),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final urls = widget.urls;
    if (urls.isEmpty) {
      return SizedBox(
        height: widget.height,
        child: ColoredBox(
          color: AppTheme.sand,
          child: const Center(child: Icon(Icons.home_work_outlined, size: 60)),
        ),
      );
    }

    return Column(
      children: [
        // Picha kuu: inaonekana yote bila kukatwa.
        SizedBox(
          height: widget.height,
          child: PageView.builder(
            controller: _controller,
            itemCount: urls.length,
            onPageChanged: (index) => setState(() => _selected = index),
            itemBuilder: (_, index) => GestureDetector(
              onTap: _openFullView,
              child: ColoredBox(
                color: Colors.white,
                child: _image(urls[index], BoxFit.contain),
              ),
            ),
          ),
        ),
        // Picha ndogo: gusa yoyote kuiona kwenye fremu kuu.
        if (urls.length > 1)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Wrap(
              alignment: WrapAlignment.center,
              spacing: 10,
              runSpacing: 10,
              children: [
                for (var i = 0; i < urls.length; i++)
                  GestureDetector(
                    onTap: () => _select(i),
                    child: Container(
                      width: 76,
                      height: 76,
                      padding: const EdgeInsets.all(3),
                      decoration: BoxDecoration(
                        color: Colors.white,
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(
                          color: i == _selected ? AppTheme.primary : Colors.black12,
                          width: i == _selected ? 2.5 : 1,
                        ),
                      ),
                      child: ClipRRect(
                        borderRadius: BorderRadius.circular(8),
                        child: _image(urls[i], BoxFit.cover),
                      ),
                    ),
                  ),
              ],
            ),
          ),
      ],
    );
  }
}
